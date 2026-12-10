"""Ops: price statistics (all, published or not, with the source split), series for charts, and the market CSV
import."""
from __future__ import annotations

import uuid
from datetime import date

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.admin_farmers import ops_staff
from app.buying.views import Lookups
from app.deps import get_session, same_origin
from app.matching import engine
from app.models import User
from app.prices import imports
from app.prices.insights import stat_row
from app.prices.models import MarketDataImport, PriceStat
from app.database import utcnow

router = APIRouter(prefix="/api/admin", tags=["ops: prices"], dependencies=[Depends(same_origin), Depends(ops_staff)])
MAX_BYTES = 2 * 1024 * 1024


@router.get("/price-stats")
async def price_stats(country: str | None = None, crop: str | None = None, grade: str = "any",
                      area: str = Query("*", description="admin area id, or * for the whole country"),
                      period_type: str = Query("month", pattern="^(week|month)$"),
                      source: str | None = Query(None, pattern="^(offers|deals|market|combined)$"),
                      date_from: date | None = None, date_to: date | None = None,
                      session: AsyncSession = Depends(get_session)):
    stmt = select(PriceStat).where(PriceStat.grade == grade, PriceStat.area_key == area,
                                   PriceStat.period_type == period_type)
    if country:
        stmt = stmt.where(PriceStat.country == country.upper())
    if crop:
        stmt = stmt.where(PriceStat.crop_id == crop)
    if source:
        stmt = stmt.where(PriceStat.source == source)
    if date_from:
        stmt = stmt.where(PriceStat.period_start >= date_from)
    if date_to:
        stmt = stmt.where(PriceStat.period_start <= date_to)
    rows = (await session.execute(stmt.order_by(PriceStat.crop_id, PriceStat.period_start, PriceStat.source))).scalars().all()
    lk, ix = await Lookups.load(session), await engine.area_index(session)
    items = []
    for r in rows:
        a = ix.get(r.area_key)
        items.append({**stat_row(r, lk.symbol(r.country), a.name if a else None),
                      "crop_name": lk.crops.get(r.crop_id, r.crop_id), "currency_symbol": lk.symbol(r.country)})
    return {"items": items}


@router.get("/price-areas")
async def price_areas(country: str, session: AsyncSession = Depends(get_session)):
    ix = await engine.area_index(session)
    rows = [a for a in ix.areas.values() if a.country == country.upper()]
    return {"items": [{"id": a.id, "name": a.name, "level": a.level, "parent_id": a.parent_id}
                      for a in sorted(rows, key=lambda a: (a.parent_id or a.id, a.level, a.name))]}


@router.get("/market-data/imports")
async def list_imports(session: AsyncSession = Depends(get_session)):
    rows = (await session.execute(select(MarketDataImport).order_by(MarketDataImport.created_at.desc()).limit(100))).scalars()
    return {"items": [imports.import_row(m) for m in rows]}


@router.post("/market-data/imports", status_code=201)
async def upload(file: UploadFile = File(...), user: User = Depends(ops_staff),
                 session: AsyncSession = Depends(get_session)):
    data = await file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(413, {"code": "too_large", "message": "The file is larger than 2 MB."})
    try:
        imp = await imports.run(session, file.filename or "upload.csv", data, user.id, await engine.area_index(session),
                                utcnow().date())
    except imports.ImportError_ as e:
        raise HTTPException(422, {"code": "invalid_file", "message": str(e)}) from None
    return imports.import_row(imp)


@router.delete("/market-data/imports/{import_id}")
async def delete_import(import_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    imp = await session.get(MarketDataImport, import_id)
    if imp is None or imp.status == "deleted":
        raise HTTPException(404, {"code": "not_found", "message": "Import not found."})
    removed = await imports.remove(session, imp)
    return {**imports.import_row(imp), "observations_removed": removed}
