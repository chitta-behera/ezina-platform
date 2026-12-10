"""Buyer API for buying requests: /api/buyer/buying-requests. Only the buyer's own requests; changes need a
verified buyer (checked in app/buying/service.py)."""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.buying import rules, service
from app.buying.models import BuyingRequest, BuyingRequestHistory, Country, RequestStatus
from app.buying.views import Lookups, history_row, request_row
from app.deps import get_session, require_roles, same_origin
from app.models import Buyer, BuyerStatus, Role, User

router = APIRouter(prefix="/api/buyer/buying-requests", tags=["buyer: buying requests"],
                   dependencies=[Depends(same_origin)])
buyer_only = require_roles(Role.BUYER)

Qty = Decimal | None
TEXT = 2000


class RequestBody(BaseModel):
    crop_id: str | None = Field(None, max_length=50)
    variety_id: str | None = Field(None, max_length=80)
    variety_any: bool = False
    variety_other_text: str | None = Field(None, max_length=200)
    grade_code: str | None = Field(None, max_length=30)
    grade_other_text: str | None = Field(None, max_length=200)
    quality_spec_text: str | None = Field(None, max_length=TEXT)
    qty_min: Decimal | None = Field(None, max_digits=16, decimal_places=3)
    qty_max: Decimal | None = Field(None, max_digits=16, decimal_places=3)
    qty_unit: str | None = Field(None, max_length=10)
    kg_per_pack: Decimal | None = Field(None, max_digits=10, decimal_places=3)
    price_min: Decimal | None = Field(None, max_digits=14, decimal_places=2)
    price_max: Decimal | None = Field(None, max_digits=14, decimal_places=2)
    price_unit: str | None = Field(None, max_length=10)
    frequency: str | None = Field(None, max_length=10)
    delivery_date_from: date | None = None
    delivery_date_to: date | None = None
    start_date: date | None = None
    end_date: date | None = None
    preferred_delivery_day: int | None = None
    locations: list[str] = Field(default_factory=list, max_length=50)
    fulfilment_mode: str | None = Field(None, max_length=20)
    delivery_address: str | None = Field(None, max_length=TEXT)
    collection_notes: str | None = Field(None, max_length=TEXT)
    packaging_text: str | None = Field(None, max_length=200)
    payment_terms: str | None = Field(None, max_length=20)
    payment_terms_other: str | None = Field(None, max_length=200)
    payment_methods: list[str] = Field(default_factory=list, max_length=10)

    def fields(self) -> rules.Fields:
        return rules.Fields(**self.model_dump(exclude={"submit", "expected_version"}))


class CreateBody(RequestBody):
    submit: bool = False  # false: save as a draft


class UpdateBody(RequestBody):
    expected_version: int
    submit: bool = False


class VersionBody(BaseModel):
    expected_version: int


class CancelBody(VersionBody):
    reason: str | None = Field(None, max_length=TEXT)


def http(e: service.BuyingError) -> HTTPException:
    return HTTPException(e.status_code, {"code": e.code, "message": str(e), "field": e.field})


async def _verified(session: AsyncSession, user: User) -> bool:
    b = await session.get(Buyer, user.id)
    return b is not None and b.status == BuyerStatus.VERIFIED.value and user.is_active


async def detail(session: AsyncSession, r: BuyingRequest, user: User) -> dict:
    lk = await Lookups.load(session)
    out = request_row(r, await service.locations(session, r.id), lk, await _verified(session, user))
    history = (await session.execute(
        select(BuyingRequestHistory).where(BuyingRequestHistory.buying_request_id == r.id)
        .order_by(BuyingRequestHistory.created_at)
    )).scalars().all()
    # the buyer sees "you" and "the Ezina team", never Ops users' names
    out["history"] = [{**history_row(h, {}), "by": {"buyer": "You", "ops": "Ezina team"}.get(h.actor, "Ezina (automatic)")}
                      for h in history]
    out["renewals"] = [str(i) for i in (await session.execute(
        select(BuyingRequest.id).where(BuyingRequest.renewed_from_id == r.id).order_by(BuyingRequest.created_at)
    )).scalars()]
    return out


async def run(session: AsyncSession, user: User, coro) -> dict:
    try:
        r = await coro
    except service.BuyingError as e:
        raise http(e) from None
    await session.refresh(r)
    return await detail(session, r, user)


# ------------------------------------------------------------------ read
@router.get("/form-defaults")
async def form_defaults(user: User = Depends(buyer_only), session: AsyncSession = Depends(get_session)):
    """What the form shows and can't be typed: the currency of the buyer's country, and the default delivery
    address (the business address)."""
    b = await session.get(Buyer, user.id)
    c = await session.get(Country, b.country) if b and b.country else None
    verified = await _verified(session, user)
    reason = None
    if not verified:
        reason = "Your buyer account must be verified before you can create buying requests."
    elif c is None or not c.active:
        reason = "Buying requests are not open for buyers in your country yet. Please contact Ezina."
    return {"can_create": reason is None, "reason": reason, "country": b.country if b else None,
            "currency": c.currency if c else None, "currency_symbol": c.currency_symbol if c else None,
            "timezone": c.timezone if c else None, "delivery_address": b.business_address if b else None}


async def _match_counts(session: AsyncSession, user: User, ids: list) -> dict:
    """Per request: matches the buyer can see, and how many still wait for the buyer's answer."""
    from sqlalchemy import case

    from app.matching.models import SHOWN_TO_PARTIES, Match
    if not ids:
        return {}
    waiting = case((Match.buyer_response.is_(None) & Match.status.in_(("notified", "farmer_interested")), 1), else_=0)
    rows = (await session.execute(
        select(Match.buying_request_id, func.count(), func.sum(waiting))
        .where(Match.buyer_id == user.id, Match.buying_request_id.in_(ids),
               Match.status.in_([s.value for s in SHOWN_TO_PARTIES]))
        .group_by(Match.buying_request_id))).all()
    return {rid: {"count": n, "awaiting_you": int(w or 0)} for rid, n, w in rows}


@router.get("")
async def list_requests(status: RequestStatus | None = None, limit: int = Query(100, ge=1, le=200),
                        offset: int = Query(0, ge=0), user: User = Depends(buyer_only),
                        session: AsyncSession = Depends(get_session)):
    base = select(BuyingRequest).where(BuyingRequest.buyer_id == user.id)
    counts = dict((await session.execute(
        select(BuyingRequest.status, func.count()).where(BuyingRequest.buyer_id == user.id).group_by(BuyingRequest.status)
    )).all())
    if status:
        base = base.where(BuyingRequest.status == status.value)
    total = (await session.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
    rows = (await session.execute(base.order_by(BuyingRequest.updated_at.desc()).limit(limit).offset(offset))).scalars().all()
    lk, verified = await Lookups.load(session), await _verified(session, user)
    found = await _match_counts(session, user, [r.id for r in rows])
    items = [{**request_row(r, await service.locations(session, r.id), lk, verified),
              "matches": found.get(r.id, {"count": 0, "awaiting_you": 0})} for r in rows]
    return {"total": total, "items": items, "limit": limit, "offset": offset,
            "counts": {**{s.value: counts.get(s.value, 0) for s in RequestStatus}, "all": sum(counts.values())}}


@router.get("/{request_id}")
async def get_request(request_id: uuid.UUID, user: User = Depends(buyer_only), session: AsyncSession = Depends(get_session)):
    try:
        r = await service.own_request(session, user, request_id)
    except service.BuyingError as e:
        raise http(e) from None
    return await detail(session, r, user)


# ------------------------------------------------------------------ change
@router.post("", status_code=201)
async def create_request(body: CreateBody, user: User = Depends(buyer_only), session: AsyncSession = Depends(get_session)):
    return await run(session, user, service.create(session, user, body.fields(), body.submit))


@router.put("/{request_id}")
async def update_request(request_id: uuid.UUID, body: UpdateBody, user: User = Depends(buyer_only),
                         session: AsyncSession = Depends(get_session)):
    return await run(session, user, service.edit(session, user, request_id, body.fields(), body.expected_version,
                                                 body.submit))


@router.post("/{request_id}/submit")
async def submit_request(request_id: uuid.UUID, body: VersionBody, user: User = Depends(buyer_only),
                         session: AsyncSession = Depends(get_session)):
    return await run(session, user, service.submit(session, user, request_id, body.expected_version))


@router.post("/{request_id}/pause")
async def pause_request(request_id: uuid.UUID, body: VersionBody, user: User = Depends(buyer_only),
                        session: AsyncSession = Depends(get_session)):
    return await run(session, user, service.pause(session, user, request_id, body.expected_version))


@router.post("/{request_id}/resume")
async def resume_request(request_id: uuid.UUID, body: VersionBody, user: User = Depends(buyer_only),
                         session: AsyncSession = Depends(get_session)):
    return await run(session, user, service.resume(session, user, request_id, body.expected_version))


@router.post("/{request_id}/cancel")
async def cancel_request(request_id: uuid.UUID, body: CancelBody, user: User = Depends(buyer_only),
                         session: AsyncSession = Depends(get_session)):
    return await run(session, user, service.cancel(session, user, request_id, body.expected_version, body.reason))


@router.post("/{request_id}/renew", status_code=201)
async def renew_request(request_id: uuid.UUID, body: RequestBody, user: User = Depends(buyer_only),
                        session: AsyncSession = Depends(get_session)):
    """Body: the full request with the new dates (the form starts from a copy of the original)."""
    return await run(session, user, service.renew(session, user, request_id, body.fields()))
