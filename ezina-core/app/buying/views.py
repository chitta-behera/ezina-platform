"""Response shapes for buying requests (buyer and Ops), with display strings in the buyer's own units and the
normalised per-kg values next to them."""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.buying import rules
from app.buying.models import BuyingRequest, BuyingRequestHistory, Country, Grade
from app.database import aware, utcnow

UNIT_ONE = {"kg": "kg", "tonne": "tonne", "bag": "bag", "crate": "crate"}
UNIT_MANY = {"kg": "kg", "tonne": "tonnes", "bag": "bags", "crate": "crates"}
FREQUENCY = {"one_time": "One-time", "weekly": "Weekly", "monthly": "Monthly"}
PER_DELIVERY = {"weekly": "per week", "monthly": "per month"}
PAYMENT_TERMS = {"on_delivery": "On collection / delivery", "within_3_days": "Within 3 days of delivery",
                 "within_7_days": "Within 7 days", "within_14_days": "Within 14 days", "within_30_days": "Within 30 days",
                 "other": "Other"}
PAYMENT_METHODS = {"bank_transfer": "Bank transfer", "mobile_money": "Mobile money", "cash": "Cash"}
FULFILMENT = {"buyer_collects": "Buyer collects", "farmer_delivers": "Farmer delivers"}
WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def iso(v) -> str | None:
    return v.isoformat() if v is not None else None


def num(v) -> float | None:
    return float(v) if v is not None else None


def fmt(v: Decimal | float | None, places: int = 2) -> str:
    """1000 -> "1,000"; 12.500 -> "12.5" (at most `places` decimals, no trailing zeros)."""
    if v is None:
        return "—"
    d = Decimal(str(v))
    if d == d.to_integral_value():
        return f"{d:,.0f}"
    return f"{d:,.{places}f}".rstrip("0").rstrip(".")


def money(symbol: str, v) -> str:
    sep = " " if len(symbol) > 1 and symbol[-1].isalpha() else ""  # "KSh 9.80", "P9.80", "₹9.80"
    return f"{symbol}{sep}{Decimal(str(v)):,.2f}"


def price_text(symbol: str, lo, hi, unit: str | None) -> str | None:
    if lo is None or hi is None or not unit:
        return None
    rng = money(symbol, lo) if lo == hi else f"{money(symbol, lo)}–{money(symbol, hi)}"
    return f"{rng}/{UNIT_ONE.get(unit, unit)}"


def qty_text(r: BuyingRequest) -> str | None:
    if r.qty_min is None or r.qty_max is None or not r.qty_unit:
        return None
    rng = fmt(r.qty_min, 3) if r.qty_min == r.qty_max else f"{fmt(r.qty_min, 3)}–{fmt(r.qty_max, 3)}"
    out = f"{rng} {UNIT_MANY.get(r.qty_unit, r.qty_unit)}"
    if r.qty_unit in rules.PACKS and r.kg_per_pack:
        out += f" ({fmt(r.kg_per_pack, 3)} kg each)"
    if r.frequency in PER_DELIVERY:
        out += f" {PER_DELIVERY[r.frequency]}"
    return out


def dates_text(r: BuyingRequest) -> str | None:
    def d(x):
        return x.strftime("%d %b %Y") if x else "—"
    if r.frequency == "one_time" and r.delivery_date_from:
        return d(r.delivery_date_from) if not r.delivery_date_to else f"{d(r.delivery_date_from)} – {d(r.delivery_date_to)}"
    if r.frequency in PER_DELIVERY and r.start_date:
        out = f"{FREQUENCY[r.frequency]}, {d(r.start_date)} – {d(r.end_date)}"
        if r.preferred_delivery_day:
            day = (WEEKDAYS[r.preferred_delivery_day - 1] + "s" if r.frequency == "weekly"
                   else f"day {r.preferred_delivery_day} of the month")
            out += f" (preferably {day})"
        return out
    return None


class Lookups:
    """Names for crops, varieties and grades, and the country (currency symbol), loaded once per response."""

    def __init__(self, crops: dict, varieties: dict, grades: dict, countries: dict):
        self.crops, self.varieties, self.grades, self.countries = crops, varieties, grades, countries

    @classmethod
    async def load(cls, session: AsyncSession) -> "Lookups":
        from ezina_domain.models import Crop, CropVariety
        crops = {c.id: (c.names_by_locale or {}).get("en") or c.id for c in (await session.execute(select(Crop))).scalars()}
        varieties = {v.id: v.name for v in (await session.execute(select(CropVariety))).scalars()}
        grades = {g.code: g.label for g in (await session.execute(select(Grade))).scalars()}
        countries = {c.code: c for c in (await session.execute(select(Country))).scalars()}
        return cls(crops, varieties, grades, countries)

    def symbol(self, code: str) -> str:
        c = self.countries.get(code)
        return c.currency_symbol if c else ""

    def timezone(self, code: str) -> str | None:
        c = self.countries.get(code)
        return c.timezone if c else None

    def variety(self, r: BuyingRequest) -> str | None:
        if r.variety_any:
            return "Any variety"
        if r.variety_id:
            return self.varieties.get(r.variety_id, r.variety_id)
        return r.variety_other_text

    def grade(self, r: BuyingRequest) -> str | None:
        if not r.grade_code:
            return None
        label = self.grades.get(r.grade_code, r.grade_code)
        return f"{label}: {r.grade_other_text}" if r.grade_other_text else label


def request_row(r: BuyingRequest, locs: list[str], lk: Lookups, buyer_verified: bool = True,
                now: datetime | None = None) -> dict:
    now = now or utcnow()
    expires = aware(r.expires_at)
    sym = lk.symbol(r.country)
    days_left = None
    if expires and expires > now and r.status in ("active", "paused", "pending_review", "needs_info"):
        days_left = max(0, (expires - now).days)
    return {
        "id": str(r.id), "status": r.status, "version": r.version, "country": r.country,
        "timezone": lk.timezone(r.country),  # the country's: expiry and dates are shown in it
        "crop_id": r.crop_id, "crop_name": lk.crops.get(r.crop_id, r.crop_id),
        "variety_id": r.variety_id, "variety_any": r.variety_any, "variety_other_text": r.variety_other_text,
        "variety_label": lk.variety(r),
        "grade_code": r.grade_code, "grade_other_text": r.grade_other_text, "grade_label": lk.grade(r),
        "quality_spec_text": r.quality_spec_text,
        "qty_min": num(r.qty_min), "qty_max": num(r.qty_max), "qty_unit": r.qty_unit, "kg_per_pack": num(r.kg_per_pack),
        "min_qty_kg": num(r.min_qty_kg), "max_qty_kg": num(r.max_qty_kg), "quantity_text": qty_text(r),
        "currency": r.currency, "currency_symbol": sym,
        "price_min": num(r.price_min), "price_max": num(r.price_max), "price_unit": r.price_unit,
        "price_min_per_kg": num(r.price_min_per_kg), "price_max_per_kg": num(r.price_max_per_kg),
        "price_text": price_text(sym, r.price_min, r.price_max, r.price_unit),
        "price_per_kg_text": price_text(sym, r.price_min_per_kg, r.price_max_per_kg, "kg"),
        "frequency": r.frequency, "frequency_label": FREQUENCY.get(r.frequency or "", None),
        "delivery_date_from": iso(r.delivery_date_from), "delivery_date_to": iso(r.delivery_date_to),
        "start_date": iso(r.start_date), "end_date": iso(r.end_date),
        "preferred_delivery_day": r.preferred_delivery_day, "dates_text": dates_text(r),
        "locations": locs,
        "fulfilment_mode": r.fulfilment_mode, "fulfilment_label": FULFILMENT.get(r.fulfilment_mode or "", None),
        "delivery_address": r.delivery_address, "collection_notes": r.collection_notes,
        "packaging_text": r.packaging_text,
        "payment_terms": r.payment_terms, "payment_terms_other": r.payment_terms_other,
        "payment_terms_label": (r.payment_terms_other if r.payment_terms == "other"
                                else PAYMENT_TERMS.get(r.payment_terms or "", None)),
        "payment_methods": list(r.payment_methods or []),
        "payment_methods_label": ", ".join(PAYMENT_METHODS.get(m, m) for m in (r.payment_methods or [])) or None,
        "expires_at": iso(expires), "days_left": days_left,
        "expiring_soon": rules.expiring_soon(r.status, expires, now),
        "renewed_from_id": str(r.renewed_from_id) if r.renewed_from_id else None,
        "cancel_reason": r.cancel_reason, "review_note": r.review_note, "reviewed_at": iso(r.reviewed_at),
        "submitted_at": iso(r.submitted_at), "created_at": iso(r.created_at), "updated_at": iso(r.updated_at),
        "actions": rules.actions(r.status, expires, now, buyer_verified),
    }


def history_row(h: BuyingRequestHistory, names: dict[str, str]) -> dict:
    who = None
    if h.actor == "system":
        who = "Ezina (automatic)"
    elif h.changed_by:
        who = names.get(str(h.changed_by))
    return {"version": h.version, "change_type": h.change_type, "from_status": h.from_status, "to_status": h.to_status,
            "actor": h.actor, "by": who, "note": h.note, "at": iso(h.created_at)}


DIFF_FIELDS = [
    ("crop_id", "Crop"), ("variety_id", "Variety"), ("variety_any", "Any variety"),
    ("variety_other_text", "Variety (typed)"), ("grade_code", "Grade"), ("grade_other_text", "Grade (typed)"),
    ("quality_spec_text", "Quality specifications"), ("qty_min", "Minimum quantity"), ("qty_max", "Maximum quantity"),
    ("qty_unit", "Quantity unit"), ("kg_per_pack", "kg per bag / crate"), ("price_min", "Minimum price"),
    ("price_max", "Maximum price"), ("price_unit", "Price per"), ("frequency", "Frequency"),
    ("delivery_date_from", "Delivery date (from)"), ("delivery_date_to", "Delivery date (to)"),
    ("start_date", "Start date"), ("end_date", "End date"), ("preferred_delivery_day", "Preferred delivery day"),
    ("locations", "Sourcing locations"), ("fulfilment_mode", "Collection or delivery"),
    ("delivery_address", "Delivery address"), ("collection_notes", "Collection notes"), ("packaging_text", "Packaging"),
    ("payment_terms", "Payment terms"), ("payment_terms_other", "Payment terms (typed)"),
    ("payment_methods", "Payment methods"),
]


def _shown(field: str, v, lk: Lookups):
    if v in (None, "", []):
        return None
    if field == "crop_id":
        return lk.crops.get(v, v)
    if field == "variety_id":
        return lk.varieties.get(v, v)
    if field == "grade_code":
        return lk.grades.get(v, v)
    if field == "payment_terms":
        return PAYMENT_TERMS.get(v, v)
    if field == "payment_methods":
        return ", ".join(PAYMENT_METHODS.get(m, m) for m in v)
    if field == "locations":
        return ", ".join(v)
    if field == "fulfilment_mode":
        return FULFILMENT.get(v, v)
    if field in ("qty_unit", "price_unit"):
        return UNIT_ONE.get(v, v)
    if field == "frequency":
        return FREQUENCY.get(v, v)
    if isinstance(v, bool):
        return "Yes" if v else "No"
    return v


def changes_since_approval(history: list[BuyingRequestHistory], current: dict, lk: Lookups) -> dict:
    approved = [h for h in history if h.change_type == "approve"]
    if not approved:
        return {"last_approved_version": None, "approved_at": None, "changes": []}
    base = approved[-1]
    before = base.data_json or {}
    changes = []
    for f, label in DIFF_FIELDS:
        b, a = before.get(f), current.get(f)
        if f in ("locations", "payment_methods"):
            b, a = list(b or []), list(a or [])
        if isinstance(b, (int, float)) and isinstance(a, (int, float)):
            same = float(b) == float(a)
        else:
            same = b == a
        if not same and not (b in (None, "", []) and a in (None, "", [])):
            changes.append({"field": f, "label": label, "before": _shown(f, b, lk), "after": _shown(f, a, lk)})
    return {"last_approved_version": base.version, "approved_at": iso(base.created_at), "changes": changes}
