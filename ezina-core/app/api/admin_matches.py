"""Ops: the match queue, details, group view per buying request, review actions, bulk approve; matching settings
(admins edit) and background job runs."""
from __future__ import annotations

import uuid
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.admin_buying import buyer_summary
from app.api.admin_farmers import ops_staff
from app.buying.models import BuyingRequest, BuyingRequestLocation
from app.buying.views import Lookups, request_row
from app.container import Container
from app.deps import get_container, get_session, require_roles, same_origin
from app.matching import config as cfg_mod
from app.matching import engine, service
from app.matching.models import ConfigChange, JobRun, Match, MatchEvent, MatchStatus
from app.matching.rules import FLAG_LABELS
from app.matching.views import area_label, crop_photos, event_row, ops_row
from app.models import Buyer, Role, User
from app.ops_views import Catalog, crop_row, farmer_row, media_row, user_names
from app.prices.insights import compare, insight
from ezina_domain.models import CropRegistration, Farmer, FarmerMatchNotification

router = APIRouter(prefix="/api/admin", tags=["ops: matching"], dependencies=[Depends(same_origin), Depends(ops_staff)])
admin_only = require_roles(Role.ADMIN)
S = MatchStatus
TABS: dict[str, list[str]] = {
    "suggested": [S.SUGGESTED.value],
    "ops_approved": [S.OPS_APPROVED.value],
    "notified": [S.NOTIFIED.value, S.FARMER_INTERESTED.value, S.BUYER_INTERESTED.value],
    "both_interested": [S.BOTH_INTERESTED.value],
    "connected": [S.CONNECTED.value],
    "closed": [S.DECLINED.value, S.INVALIDATED.value, S.EXPIRED.value, S.OPS_REJECTED.value],
}


def http(e: service.MatchError) -> HTTPException:
    return HTTPException(e.status_code, {"code": e.code, "message": str(e), "field": e.field})


# ------------------------------------------------------------------ queue
@router.get("/matches/counts")
async def counts(session: AsyncSession = Depends(get_session)):
    rows = dict((await session.execute(select(Match.status, func.count()).group_by(Match.status))).all())
    out = {s.value: rows.get(s.value, 0) for s in S}
    out.update({f"tab_{k}": sum(rows.get(s, 0) for s in v) for k, v in TABS.items()})
    out["all"] = sum(rows.values())
    return out


@router.get("/matches")
async def list_matches(
    tab: str | None = Query(None, pattern="^(suggested|ops_approved|notified|both_interested|connected|closed)$"),
    status: MatchStatus | None = None, crop: str | None = None, country: str | None = None,
    district: str | None = Query(None, description="admin area id: the farm's area or its parent"),
    score_min: int | None = Query(None, ge=0, le=100), score_max: int | None = Query(None, ge=0, le=100),
    flag: str | None = None, created_from: date | None = None, created_to: date | None = None,
    buying_request_id: uuid.UUID | None = None, q: str | None = Query(None, max_length=100),
    sort: str = Query("score", pattern="^(score|created_at|updated_at)$"), order: str = Query("desc", pattern="^(asc|desc)$"),
    limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_session),
):
    stmt = select(Match)
    if tab:
        stmt = stmt.where(Match.status.in_(TABS[tab]))
    if status:
        stmt = stmt.where(Match.status == status.value)
    if crop:
        stmt = stmt.where(Match.crop_id == crop)
    if country:
        stmt = stmt.where(Match.country == country.upper())
    if district:
        ix = await engine.area_index(session)
        ids = [a.id for a in ix.areas.values() if a.id == district or a.parent_id == district]
        stmt = stmt.where(Match.farm_area_id.in_(ids or [district]))
    if score_min is not None:
        stmt = stmt.where(Match.score >= score_min)
    if score_max is not None:
        stmt = stmt.where(Match.score <= score_max)
    if created_from:
        stmt = stmt.where(func.date(Match.created_at) >= created_from)
    if created_to:
        stmt = stmt.where(func.date(Match.created_at) <= created_to)
    if buying_request_id:
        stmt = stmt.where(Match.buying_request_id == buying_request_id)
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(
            Match.farmer_id.in_(select(Farmer.id).where(Farmer.full_name.ilike(like))),
            Match.buyer_id.in_(select(Buyer.user_id).where(Buyer.company_name.ilike(like))),
            Match.buyer_id.in_(select(User.id).where(or_(User.email.ilike(like), User.first_name.ilike(like),
                                                          User.last_name.ilike(like))))))
    rows = list((await session.execute(stmt)).scalars().all())
    if flag:  # flags are a JSON list: filter in Python (portable across PostgreSQL / SQLite)
        rows = [m for m in rows if flag in (m.flags or [])]
    key = {"score": lambda m: (m.score, m.created_at), "created_at": lambda m: m.created_at,
           "updated_at": lambda m: m.updated_at}[sort]
    rows.sort(key=key, reverse=order == "desc")
    lk, ix = await Lookups.load(session), await engine.area_index(session)
    page = rows[offset:offset + limit]
    return {"total": len(rows), "limit": limit, "offset": offset,
            "items": [await ops_row(session, m, lk, ix) for m in page],
            "flags": [{"code": k, "label": v} for k, v in FLAG_LABELS.items()]}


# ------------------------------------------------------------------ detail
async def _detail(session: AsyncSession, m: Match, c: Container) -> dict:
    lk, ix, cat = await Lookups.load(session), await engine.area_index(session), await Catalog.load(session)
    row = await ops_row(session, m, lk, ix)
    crop = await session.get(CropRegistration, m.crop_registration_id)
    farmer = await session.get(Farmer, m.farmer_id)
    req = await session.get(BuyingRequest, m.buying_request_id)
    b, u = await session.get(Buyer, m.buyer_id), await session.get(User, m.buyer_id)
    locs = (await session.execute(select(BuyingRequestLocation).where(
        BuyingRequestLocation.buying_request_id == req.id).order_by(BuyingRequestLocation.sort_order))).scalars().all()
    events = (await session.execute(select(MatchEvent).where(MatchEvent.match_id == m.id)
                                    .order_by(MatchEvent.created_at))).scalars().all()
    names = await user_names(session, {e.actor_id for e in events if e.actor == "ops" and e.actor_id})
    notes = (await session.execute(select(FarmerMatchNotification).where(FarmerMatchNotification.match_id == m.id)
                                   .order_by(FarmerMatchNotification.created_at))).scalars().all()
    farm_area = ix.get(m.farm_area_id)
    point = engine.farm_location(crop, farmer, ix)[1]
    reason, _expired = await engine.el.pair_ineligible_reason(session, m.crop_registration_id, m.buying_request_id)
    stat = await insight(session, req.country, req.crop_id, m.farm_area_id, req.grade_code, ix, lk.symbol(req.country),
                         lk.crops.get(req.crop_id))
    price = compare(float(req.price_min_per_kg) if req.price_min_per_kg is not None else None,
                    float(req.price_max_per_kg) if req.price_max_per_kg is not None else None,
                    stat.get("median") if stat.get("available") else None)
    return {
        **row, "score_breakdown": m.score_breakdown, "snapshot": m.snapshot, "eligible": reason is None,
        "ineligible_reason": reason,
        "crop": {**crop_row(crop, cat), "photos": [media_row(p, c.settings) for p in await crop_photos(session, crop.id)],
                 "farm_area": area_label(ix, farm_area), "point": list(point) if point else None},
        "farmer_detail": farmer_row(farmer),
        "request": {**request_row(req, [x.location_text for x in locs], lk),
                    "areas": [{"text": x.location_text, "area_id": x.admin_area_id,
                               "label": area_label(ix, ix.get(x.admin_area_id)),
                               "centre": list(ix.centre(ix.get(x.admin_area_id)) or []) or None} for x in locs]},
        "buyer_detail": buyer_summary(b, u),
        "events": [event_row(e, names) for e in events],
        "notifications": [{"kind": n.kind, "status": n.status, "result": n.result, "attempts": n.attempts,
                           "sent_at": n.sent_at.isoformat() if n.sent_at else None,
                           "created_at": n.created_at.isoformat() if n.created_at else None} for n in notes],
        "price": {"insight": stat, "comparison": price},
        "can": {"approve": m.status == S.SUGGESTED.value and reason is None,
                "reject": m.status in (S.SUGGESTED.value, S.OPS_APPROVED.value),
                "connect": m.status == S.BOTH_INTERESTED.value and reason is None, "note": True},
    }


@router.get("/matches/{match_id}")
async def get_match(match_id: uuid.UUID, session: AsyncSession = Depends(get_session),
                    c: Container = Depends(get_container)):
    m = await session.get(Match, match_id)
    if m is None:
        raise HTTPException(404, {"code": "not_found", "message": "Match not found."})
    return await _detail(session, m, c)


@router.get("/matches/by-request/{request_id}")
async def by_request(request_id: uuid.UUID, include_closed: bool = False, session: AsyncSession = Depends(get_session)):
    """All crops matched to one buying request, and how much they can supply together against the buyer's range."""
    req = await session.get(BuyingRequest, request_id)
    if req is None:
        raise HTTPException(404, {"code": "not_found", "message": "Buying request not found."})
    stmt = select(Match).where(Match.buying_request_id == request_id)
    if not include_closed:
        stmt = stmt.where(Match.status.notin_(TABS["closed"]))
    rows = (await session.execute(stmt.order_by(Match.score.desc()))).scalars().all()
    lk, ix = await Lookups.load(session), await engine.area_index(session)
    items = [await ops_row(session, m, lk, ix) for m in rows]
    total_kg = 0.0
    for m in rows:
        crop = await session.get(CropRegistration, m.crop_registration_id)
        total_kg += float(crop.sale_qty_kg or 0) if crop else 0
    lo, hi = float(req.min_qty_kg or 0), float(req.max_qty_kg or 0)
    locs = (await session.execute(select(BuyingRequestLocation.location_text).where(
        BuyingRequestLocation.buying_request_id == request_id))).scalars().all()
    b, u = await session.get(Buyer, req.buyer_id), await session.get(User, req.buyer_id)
    return {"request": request_row(req, list(locs), lk), "buyer": buyer_summary(b, u), "items": items,
            "total_available_kg": total_kg, "min_qty_kg": lo, "max_qty_kg": hi,
            "coverage": "below_min" if total_kg < lo else "above_max" if total_kg > hi else "within",
            "coverage_pct_of_min": round(total_kg / lo * 100, 1) if lo else None}


class ReviewBody(BaseModel):
    action: str = Field(pattern="^(approve|reject|note|connect)$")
    note: str | None = Field(None, max_length=2000)
    expected_version: int


@router.post("/matches/{match_id}/review")
async def review(match_id: uuid.UUID, body: ReviewBody, user: User = Depends(ops_staff),
                 session: AsyncSession = Depends(get_session)):
    try:
        m = await service.review(session, match_id, body.action, body.note, body.expected_version, user)
    except service.MatchError as e:
        if e.code == "not_eligible":  # the match was closed: keep that
            await session.commit()
        raise http(e) from None
    return {"id": str(m.id), "status": m.status, "version": m.version,
            "updated_at": m.updated_at.isoformat() if m.updated_at else None}


class BulkItem(BaseModel):
    id: uuid.UUID
    expected_version: int


class BulkBody(BaseModel):
    items: list[BulkItem] = Field(min_length=1, max_length=200)


@router.post("/matches/bulk-approve")
async def bulk_approve(body: BulkBody, user: User = Depends(ops_staff), session: AsyncSession = Depends(get_session)):
    results = await service.bulk_approve(session, [(i.id, i.expected_version) for i in body.items], user)
    return {"results": results, "approved": sum(1 for r in results if r["ok"])}


# ------------------------------------------------------------------ settings
@router.get("/matching-config")
async def get_config(session: AsyncSession = Depends(get_session)):
    changes = (await session.execute(select(ConfigChange).order_by(ConfigChange.created_at.desc()).limit(50))).scalars().all()
    names = await user_names(session, {str(c.changed_by) for c in changes if c.changed_by})
    return {"settings": cfg_mod.as_rows(await cfg_mod.load(session)),
            "changes": [{"key": c.key, "label": cfg_mod.LABELS.get(c.key, c.key), "old_value": c.old_value,
                         "new_value": c.new_value, "by": names.get(str(c.changed_by), "—"),
                         "at": c.created_at.isoformat()} for c in changes]}


@router.put("/matching-config")
async def put_config(body: dict, user: User = Depends(admin_only), session: AsyncSession = Depends(get_session)):
    try:
        await cfg_mod.update(session, body.get("settings", body), user.id)
    except cfg_mod.ConfigError as e:
        raise HTTPException(422, {"code": "invalid", "message": str(e), "field": e.key}) from None
    return await get_config(session)


# ------------------------------------------------------------------ jobs
@router.get("/jobs")
async def job_runs(job: str | None = None, limit: int = Query(50, ge=1, le=200),
                   session: AsyncSession = Depends(get_session)):
    stmt = select(JobRun).order_by(JobRun.started_at.desc()).limit(limit)
    if job:
        stmt = stmt.where(JobRun.job == job)
    rows = (await session.execute(stmt)).scalars().all()
    from app.jobs import MANUAL
    return {"jobs": list(MANUAL), "items": [{"id": str(r.id), "job": r.job, "status": r.status, "counts": r.counts, "error": r.error,
                       "params": r.params, "started_at": r.started_at.isoformat(),
                       "finished_at": r.finished_at.isoformat() if r.finished_at else None} for r in rows]}


class RunBody(BaseModel):
    start: date | None = None
    end: date | None = None


@router.post("/jobs/{name}/run")
async def run_now(name: str, body: RunBody | None = None, user: User = Depends(admin_only),
                  c: Container = Depends(get_container)):
    from app.jobs import MANUAL, run_job
    if name not in MANUAL:
        raise HTTPException(404, {"code": "not_found", "message": f"Unknown job {name}."})
    body = body or RunBody()
    if body.start and body.end and body.end < body.start:
        raise HTTPException(422, {"code": "invalid", "message": "The end is before the start.", "field": "end"})
    params = {k: v.isoformat() for k, v in body.model_dump().items() if v} | {"by": str(user.id)}
    counts = await run_job(c, name, MANUAL[name](start=body.start, end=body.end), params=params)
    if counts is None:
        raise HTTPException(409, {"code": "busy", "message": "This job is running already. Try again later."})
    return {"job": name, "counts": counts}
