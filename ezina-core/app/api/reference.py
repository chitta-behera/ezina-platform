"""Reference data for forms: countries, crops, varieties of a crop, grades, areas. Any signed-in user."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.buying.models import Country, Grade
from app.deps import current_user, get_session
from ezina_domain import countries as C
from ezina_domain.models import Crop, CropVariety

router = APIRouter(prefix="/api/reference", tags=["reference"], dependencies=[Depends(current_user)])


@router.get("/countries")
async def countries(session: AsyncSession = Depends(get_session)):
    """Open countries in display order (the default, Zambia, first): currency, time zone, buyer tax ID rules."""
    rows = (await session.execute(
        select(Country).where(Country.active.is_(True)).order_by(Country.sort_order, Country.code))).scalars()
    default = C.default().code
    out = []
    for r in rows:
        c = C.get(r.code)
        out.append({
            "code": r.code, "name": r.name, "currency": r.currency, "currency_symbol": r.currency_symbol,
            "timezone": r.timezone, "default": r.code == default, "pilot": bool(c and c.pilot),
            "phone_example": c.phone_example if c else None, "admin_levels": list(c.admin_levels) if c else [],
            "tax_id_label": c.buyer.tax_id_label if c else "Tax ID",
            "tax_id_hint": c.buyer.tax_id_hint if c else None,
            "registration_label": c.buyer.registration_label if c else "Company registration number",
        })
    return {"items": out, "default": default}


@router.get("/crops")
async def crops(session: AsyncSession = Depends(get_session)):
    rows = (await session.execute(select(Crop).where(Crop.active.is_(True)).order_by(Crop.sort_order, Crop.id))).scalars()
    return {"items": [{"id": c.id, "name": (c.names_by_locale or {}).get("en") or c.id} for c in rows]}


@router.get("/crops/{crop_id}/varieties")
async def varieties(crop_id: str, session: AsyncSession = Depends(get_session)):
    rows = (await session.execute(
        select(CropVariety).where(CropVariety.crop_id == crop_id, CropVariety.active.is_(True))
        .order_by(CropVariety.sort_order, CropVariety.name)
    )).scalars()
    return {"items": [{"id": v.id, "name": v.name, "variety_type": v.variety_type} for v in rows]}


@router.get("/grades")
async def grades(crop_id: str | None = None, session: AsyncSession = Depends(get_session)):
    stmt = select(Grade).where(Grade.active.is_(True))
    stmt = stmt.where(or_(Grade.crop_id.is_(None), Grade.crop_id == crop_id)) if crop_id else stmt.where(Grade.crop_id.is_(None))
    rows = (await session.execute(stmt.order_by(Grade.sort_order, Grade.code))).scalars()
    return {"items": [{"code": g.code, "label": g.label, "description": g.description, "requires_text": g.requires_text}
                      for g in rows]}


@router.get("/areas")
async def areas(country: str, q: str | None = None, level: int | None = None, limit: int = 50,
                session: AsyncSession = Depends(get_session)):
    """Counties / sub-counties (or districts / towns, states) for place pickers; `q` matches names and aliases."""
    from app.geo.resolve import norm
    from app.matching.engine import area_index
    ix = await area_index(session)
    needle = norm(q) if q else ""
    out = []
    for a in sorted(ix.areas.values(), key=lambda a: (a.level, a.name)):
        if a.country != country.upper() or (level and a.level != level):
            continue
        if needle and not any(needle in norm(n) for n in (a.name, *a.aliases)):
            continue
        parent = ix.parent(a)
        out.append({"id": a.id, "name": a.name, "level": a.level, "kind": a.kind,
                    "label": f"{a.name}, {parent.name}" if parent else a.name})
        if len(out) >= min(limit, 500):
            break
    return {"items": out}
