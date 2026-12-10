"""Ops review of buying requests: /api/admin/buying-requests (admin or operation)."""
from __future__ import annotations

import uuid
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.admin_farmers import ops_staff
from app.api.buying_requests import http
from app.buying import service
from app.buying.models import BuyingRequest, BuyingRequestHistory, BuyingRequestLocation, Frequency, RequestStatus
from app.buying.views import Lookups, changes_since_approval, history_row, request_row
from app.buying.views import iso as _iso
from app.database import aware, utcnow
from app.deps import get_session, same_origin
from app.models import Buyer, BuyerStatus, User
from app.ops_views import reviews, user_names
from ezina_domain.enums import ReviewAction, ReviewEntity
from ezina_domain.models import Crop

router = APIRouter(prefix="/api/admin/buying-requests", tags=["ops: buying requests"],
                   dependencies=[Depends(same_origin), Depends(ops_staff)])
first_day = func.coalesce(BuyingRequest.delivery_date_from, BuyingRequest.start_date)
last_day = func.coalesce(BuyingRequest.delivery_date_to, BuyingRequest.delivery_date_from, BuyingRequest.end_date)


class Review(BaseModel):
    action: ReviewAction
    note: str | None = Field(None, max_length=2000)
    expected_version: int


def buyer_summary(b: Buyer | None, u: User | None) -> dict:
    return {
        "id": str(u.id) if u else None, "name": f"{u.first_name} {u.last_name}".strip() if u else None,
        "email": u.email if u else None, "active": u.is_active if u else False,
        "status": b.status if b else None, "verified": bool(b and b.status == BuyerStatus.VERIFIED.value and u and u.is_active),
        "company_name": b.company_name if b else None, "buyer_type": b.buyer_type if b else None,
        "country": b.country if b else None, "phone": b.phone if b else None,
        "business_address": b.business_address if b else None, "legal_name": b.legal_name if b else None,
        "registration_number": b.registration_number if b else None,
    }


def approve_block(r: BuyingRequest, buyer: dict) -> str | None:
    if r.status != RequestStatus.PENDING_REVIEW.value:
        return f"The request is {r.status.replace('_', ' ')}; only requests pending review can be approved."
    if not buyer["verified"]:
        return "The buyer is no longer verified."
    if r.expires_at is None or aware(r.expires_at) <= utcnow():
        return "The request's dates have passed."
    return None


@router.get("/counts")
async def counts(session: AsyncSession = Depends(get_session)):
    rows = dict((await session.execute(select(BuyingRequest.status, func.count()).group_by(BuyingRequest.status))).all())
    out = {s.value: rows.get(s.value, 0) for s in RequestStatus}
    return {**out, "all": sum(rows.values())}


@router.get("")
async def list_requests(
    status: RequestStatus | None = None, crop: str | None = None, country: str | None = Query(None, max_length=2),
    location: str | None = Query(None, max_length=120), frequency: Frequency | None = None,
    delivery_from: date | None = None, delivery_to: date | None = None, buyer_id: uuid.UUID | None = None,
    q: str | None = Query(None, max_length=100),
    sort: Literal["submitted_at", "created_at", "expires_at", "updated_at"] = "submitted_at",
    order: Literal["asc", "desc"] = "asc", limit: int = Query(25, ge=1, le=100), offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_session),
):
    stmt = (select(BuyingRequest, Buyer, User).join(User, User.id == BuyingRequest.buyer_id)
            .outerjoin(Buyer, Buyer.user_id == BuyingRequest.buyer_id))
    if status:
        stmt = stmt.where(BuyingRequest.status == status.value)
    if crop:
        stmt = stmt.where(BuyingRequest.crop_id == crop)
    if country:
        stmt = stmt.where(BuyingRequest.country == country.upper())
    if frequency:
        stmt = stmt.where(BuyingRequest.frequency == frequency.value)
    if buyer_id:
        stmt = stmt.where(BuyingRequest.buyer_id == buyer_id)
    if location:
        stmt = stmt.where(exists().where(BuyingRequestLocation.buying_request_id == BuyingRequest.id,
                                         func.lower(BuyingRequestLocation.location_text).contains(location.lower())))
    if delivery_from:  # the request's delivery period overlaps the range
        stmt = stmt.where(last_day >= delivery_from)
    if delivery_to:
        stmt = stmt.where(first_day <= delivery_to)
    if q and q.strip():
        like = f"%{q.strip().lower()}%"
        crop_ids = select(Crop.id).where(func.lower(Crop.id).like(like))
        stmt = stmt.where(or_(func.lower(User.email).like(like), func.lower(User.first_name + " " + User.last_name).like(like),
                              func.lower(func.coalesce(Buyer.company_name, "")).like(like),
                              BuyingRequest.crop_id.in_(crop_ids)))
    total = (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    col = getattr(BuyingRequest, sort)
    stmt = stmt.order_by(col.asc().nulls_last() if order == "asc" else col.desc().nulls_last(), BuyingRequest.id)
    rows = (await session.execute(stmt.limit(limit).offset(offset))).all()
    lk = await Lookups.load(session)
    items = []
    for r, b, u in rows:
        buyer = buyer_summary(b, u)
        block = approve_block(r, buyer)
        items.append({**request_row(r, await service.locations(session, r.id), lk, buyer["verified"]),
                      "buyer": buyer, "can_approve": block is None, "approve_blocked_reason": block})
    return {"total": total, "items": items, "limit": limit, "offset": offset}


async def _detail(session: AsyncSession, r: BuyingRequest) -> dict:
    lk = await Lookups.load(session)
    b, u = await session.get(Buyer, r.buyer_id), await session.get(User, r.buyer_id)
    buyer = buyer_summary(b, u)
    locs = await service.locations(session, r.id)
    history = (await session.execute(
        select(BuyingRequestHistory).where(BuyingRequestHistory.buying_request_id == r.id)
        .order_by(BuyingRequestHistory.created_at)
    )).scalars().all()
    names = await user_names(session, {str(h.changed_by) for h in history if h.changed_by})
    block = approve_block(r, buyer)
    current = service.snapshot(r, locs)
    renewed_from = await session.get(BuyingRequest, r.renewed_from_id) if r.renewed_from_id else None
    return {
        **request_row(r, locs, lk, buyer["verified"]), "actions": [],
        "buyer": buyer,
        "history": [history_row(h, names) for h in history],
        "review_history": await reviews(session, ReviewEntity.BUYING_REQUEST, r.id),
        "changes_since_approval": changes_since_approval(list(history), current, lk),
        "renewed_from": None if renewed_from is None else {
            "id": str(renewed_from.id), "status": renewed_from.status, "expires_at": _iso(aware(renewed_from.expires_at))},
        "can_review": r.status == RequestStatus.PENDING_REVIEW.value,
        "can_approve": block is None, "approve_blocked_reason": block,
    }


@router.get("/{request_id}")
async def get_request(request_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    r = await session.get(BuyingRequest, request_id)
    if r is None:
        raise HTTPException(404, {"code": "not_found", "message": "Buying request not found.", "field": None})
    return await _detail(session, r)


@router.get("/{request_id}/review-actions")
async def review_actions(request_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    return {"items": await reviews(session, ReviewEntity.BUYING_REQUEST, request_id)}


@router.post("/{request_id}/review")
async def review(request_id: uuid.UUID, body: Review, user: User = Depends(ops_staff),
                 session: AsyncSession = Depends(get_session)):
    try:
        r, act = await service.review(session, request_id, body.action, body.note, body.expected_version, user)
    except service.BuyingError as e:
        raise http(e) from None
    return {"buying_request_id": str(r.id), "status": r.status, "version": r.version,
            "review_action_id": str(act.id), "notification": "queued", "updated_at": _iso(aware(r.updated_at))}
