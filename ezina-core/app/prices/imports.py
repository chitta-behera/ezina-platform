"""Market price CSV import (Ops). Columns (header row, any order; names as below or the alternatives):

    country, market (or district), crop, variety_grade (or variety / grade), unit, price, currency, date

`unit`: kg, g, tonne, quintal, or a pack like `bag_90kg` / `90 kg bag` / `crate of 12kg`; the price is per that unit
and is normalised per kg. `currency` must be the country's (prices are never converted). `date`: YYYY-MM-DD or
DD/MM/YYYY, not in the future. Valid rows are imported; each invalid row is reported with its row number.
"""
from __future__ import annotations

import csv
import io
import uuid
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.buying.models import Country, Grade
from app.geo.resolve import AreaIndex, norm
from app.prices.models import MarketDataImport, PriceObservation
from app.prices.stats import d4, kg_per_unit
from ezina_domain.models import Crop, CropVariety

MAX_ROWS = 5000
COLUMNS = {
    "country": ("country",), "market": ("market", "district", "market/district", "market_district", "region"),
    "crop": ("crop",), "variety_grade": ("variety_grade", "variety/grade", "variety", "grade"),
    "unit": ("unit",), "price": ("price",), "currency": ("currency",), "date": ("date",),
}
REQUIRED = ("country", "crop", "unit", "price", "currency", "date")


class ImportError_(ValueError):
    pass


def _date(v: str) -> date | None:
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(v.strip(), fmt).date()
        except ValueError:
            continue
    return None


async def run(session: AsyncSession, filename: str, data: bytes, uploaded_by: uuid.UUID | None, ix: AreaIndex,
              today: date) -> MarketDataImport:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ImportError_("The file must be a UTF-8 CSV.") from None
    reader = csv.DictReader(io.StringIO(text))
    headers = {norm(h).replace(" ", "_"): h for h in (reader.fieldnames or [])}
    col: dict[str, str] = {}
    for key, names in COLUMNS.items():
        for n in names:
            if norm(n).replace(" ", "_") in headers:
                col[key] = headers[norm(n).replace(" ", "_")]
                break
    missing = [k for k in REQUIRED if k not in col]
    if missing:
        raise ImportError_(f"Missing columns: {', '.join(missing)}.")

    countries = {c.code: c for c in (await session.execute(select(Country).order_by(Country.sort_order, Country.code))).scalars()}
    crops: dict[str, str] = {}
    for c in (await session.execute(select(Crop))).scalars():
        for n in [c.id, *(c.names_by_locale or {}).values(), *(c.aliases or [])]:
            crops.setdefault(norm(n), c.id)
    varieties = {(v.crop_id, norm(v.name)): v.id for v in (await session.execute(select(CropVariety))).scalars()}
    grades = {}
    for g in (await session.execute(select(Grade))).scalars():
        grades[norm(g.code)] = grades[norm(g.label)] = g.code

    imp = MarketDataImport(id=uuid.uuid4(), filename=filename[:200], uploaded_by=uploaded_by)
    session.add(imp)
    errors, total, ok = [], 0, 0
    for i, row in enumerate(reader, start=2):  # row 1 is the header
        total += 1
        if total > MAX_ROWS:
            errors.append({"row": i, "field": None, "message": f"Only the first {MAX_ROWS} rows are read."})
            break

        def get(k):
            return (row.get(col[k]) or "").strip() if k in col else ""

        def bad(field, msg):
            errors.append({"row": i, "field": field, "message": msg})

        country = countries.get(get("country").upper())
        if country is None:
            bad("country", f"Unknown country '{get('country')}' (use {', '.join(countries)}).")
            continue
        crop_id = crops.get(norm(get("crop")))
        if crop_id is None:
            bad("crop", f"Unknown crop '{get('crop')}'.")
            continue
        factor = kg_per_unit(get("unit"))
        if factor is None or factor <= 0:
            bad("unit", f"Unknown unit '{get('unit')}' (kg, g, tonne, quintal, bag_90kg ...).")
            continue
        try:
            price = Decimal(get("price").replace(",", ""))
        except InvalidOperation:
            bad("price", f"'{get('price')}' is not a number.")
            continue
        if price <= 0:
            bad("price", "The price must be more than 0.")
            continue
        if get("currency").upper() != country.currency:
            bad("currency", f"{country.name} prices must be in {country.currency} (got '{get('currency')}').")
            continue
        d = _date(get("date"))
        if d is None:
            bad("date", f"'{get('date')}' is not a date (YYYY-MM-DD).")
            continue
        if d > today:
            bad("date", "The date is in the future.")
            continue
        vg = norm(get("variety_grade"))
        grade = grades.get(vg, "any") if vg else "any"
        variety_id = varieties.get((crop_id, vg)) if vg and vg not in grades else None
        market = get("market")
        area = ix.find_in(market, country.code) if market else None
        session.add(PriceObservation(
            source="market", source_ref_id=f"{imp.id}:{i}", country=country.code, crop_id=crop_id,
            variety_id=variety_id, grade=grade, admin_area_id=area.id if area else None, market_text=market[:120] or None,
            price_per_kg=d4(float(price) / factor), currency=country.currency, observed_at=d, import_id=imp.id))
        ok += 1
    imp.rows_total, imp.rows_imported, imp.errors = min(total, MAX_ROWS), ok, errors[:500]
    imp.status = "done" if ok else "failed"
    await session.flush()
    return imp


async def remove(session: AsyncSession, imp: MarketDataImport) -> int:
    res = await session.execute(delete(PriceObservation).where(PriceObservation.import_id == imp.id))
    imp.status = "deleted"
    return res.rowcount or 0


def import_row(m: MarketDataImport) -> dict:
    return {"id": str(m.id), "filename": m.filename, "rows_total": m.rows_total, "rows_imported": m.rows_imported,
            "errors": m.errors or [], "status": m.status, "uploaded_by": str(m.uploaded_by) if m.uploaded_by else None,
            "created_at": m.created_at.isoformat() if m.created_at else None}
