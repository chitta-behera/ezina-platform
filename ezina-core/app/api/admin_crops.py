"""Ops review of crop registrations (moved from ezina-connect's /api/admin). Admin and operation users."""
from __future__ import annotations

import uuid
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import review as R
from app.api.admin_farmers import ReviewDecision, ops_staff, review_error
from app.container import Container
from app.deps import get_container, get_session, same_origin
from app.models import User
from app.ops_views import (
    Catalog,
    approve_block,
    changes_since_approval,
    crop_row,
    farmer_summary,
    iso,
    media_row,
    reviews,
)
from ezina_domain.enums import CropStatus, FarmerStatus, MediaOwner, ReviewAction, ReviewEntity
from ezina_domain.models import Crop, CropRegistration, CropRegistrationHistory, CropVariety, Farmer, Media
from ezina_domain.queries import buyer_visible_crops
from ezina_domain.review_fields import CROP_FIELD_LABELS

router = APIRouter(prefix="/api/admin", tags=["ops: crops"], dependencies=[Depends(same_origin), Depends(ops_staff)])


def _month(v: str | None, field: str) -> date | None:
    if not v:
        return None
    try:
        y, m = v.split("-")[:2]
        return date(int(y), int(m), 1)
    except (ValueError, TypeError):
        raise HTTPException(422, {"field": field, "message": "Use YYYY-MM."}) from None


@router.get("/crop-catalog")
async def crop_catalog(session: AsyncSession = Depends(get_session)):
    """Crops and varieties (for the filters)."""
    crops = (await session.execute(select(Crop).order_by(Crop.sort_order, Crop.id))).scalars().all()
    varieties = (await session.execute(select(CropVariety).order_by(CropVariety.sort_order))).scalars().all()
    return {"crops": [{"id": c.id, "name": (c.names_by_locale or {}).get("en") or c.id, "active": c.active}
                      for c in crops],
            "varieties": [{"id": v.id, "crop_id": v.crop_id, "name": v.name, "variety_type": v.variety_type}
                          for v in varieties]}


@router.get("/crops/counts")
async def crop_counts(include_deleted: bool = False, session: AsyncSession = Depends(get_session)):
    q = select(CropRegistration.status, func.count()).group_by(CropRegistration.status)
    if not include_deleted:
        q = q.where(CropRegistration.deleted_at.is_(None))
    counts = {s.value: 0 for s in CropStatus} | {s: n for s, n in (await session.execute(q)).all()}
    return {**counts, "all": sum(counts.values())}


@router.get("/crops")
async def list_crops(
    status: CropStatus | None = None,
    farmer_id: uuid.UUID | None = None,
    visible_to_buyers: bool = Query(False, description="only crops buyers may see (the shared buyer-visibility rule)"),
    include_deleted: bool = False,
    crop: str | None = Query(None, max_length=50, description="crop id, e.g. maize"),
    variety_type: str | None = Query(None, max_length=20),
    country: str | None = Query(None, min_length=2, max_length=2),
    harvest_from: str | None = Query(None, description="YYYY-MM"),
    harvest_to: str | None = Query(None, description="YYYY-MM"),
    farmer_status: FarmerStatus | None = None,
    q: str | None = Query(None, max_length=100, description="farmer name or phone"),
    sort: Literal["submitted_at", "created_at", "expected_harvest_month"] = "submitted_at",
    order: Literal["asc", "desc"] = "desc",
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_session),
):
    if visible_to_buyers:
        query = buyer_visible_crops()  # already joins farmers
    else:
        query = select(CropRegistration).join(Farmer, Farmer.id == CropRegistration.farmer_id)
        if not include_deleted:
            query = query.where(CropRegistration.deleted_at.is_(None))
    if status:
        query = query.where(CropRegistration.status == status.value)
    if farmer_id:
        query = query.where(CropRegistration.farmer_id == farmer_id)
    if crop:
        query = query.where(CropRegistration.crop_id == crop)
    if variety_type:
        query = query.where(CropRegistration.variety_type == variety_type)
    if country:
        query = query.where(Farmer.country == country.upper())
    if (hf := _month(harvest_from, "harvest_from")) is not None:
        query = query.where(CropRegistration.expected_harvest_month >= hf)
    if (ht := _month(harvest_to, "harvest_to")) is not None:
        query = query.where(CropRegistration.expected_harvest_month <= ht)
    if farmer_status:
        query = query.where(Farmer.status == farmer_status.value)
    if q and q.strip():
        term = q.strip().lower()
        digits = "".join(ch for ch in term if ch.isdigit()).lstrip("0")  # 0733... (local) matches +254733...
        conds = [func.lower(Farmer.full_name).like(f"%{term}%")]
        if len(digits) >= 3:
            conds.append(Farmer.wa_id.like(f"%{digits}%"))
        query = query.where(or_(*conds))
    total = (await session.execute(select(func.count()).select_from(query.subquery()))).scalar_one()
    col = {"submitted_at": CropRegistration.submitted_at, "created_at": CropRegistration.created_at,
           "expected_harvest_month": CropRegistration.expected_harvest_month}[sort]
    ordered = col.desc().nulls_last() if order == "desc" else col.asc().nulls_last()
    rows = (await session.execute(
        query.add_columns(Farmer).order_by(ordered, CropRegistration.id).limit(limit).offset(offset))).all()
    cat = await Catalog.load(session)
    items = []
    for cr, f in rows:
        block = approve_block(cr, f)
        items.append({**crop_row(cr, cat), "farmer": farmer_summary(f), "can_approve": block is None,
                      "approve_blocked_reason": block})
    return {"total": total, "items": items, "limit": limit, "offset": offset}


async def _crop(session: AsyncSession, crop_id: uuid.UUID) -> CropRegistration:
    crop = await session.get(CropRegistration, crop_id)
    if crop is None:
        raise HTTPException(404, "crop not found")
    return crop


@router.get("/crops/{crop_id}")
async def get_crop(crop_id: uuid.UUID, session: AsyncSession = Depends(get_session),
                   c: Container = Depends(get_container)):
    crop = await _crop(session, crop_id)
    farmer = await session.get(Farmer, crop.farmer_id)
    files = (await session.execute(
        select(Media).where(Media.owner_type == MediaOwner.CROP.value, Media.owner_id == crop.id).order_by(Media.created_at)
    )).scalars().all()
    history = (await session.execute(
        select(CropRegistrationHistory).where(CropRegistrationHistory.crop_registration_id == crop.id)
        .order_by(CropRegistrationHistory.created_at)
    )).scalars().all()
    cat = await Catalog.load(session)
    current_photos = [str(m.id) for m in files if m.deleted_at is None]
    block = approve_block(crop, farmer)
    return {
        **crop_row(crop, cat),
        "photos": [media_row(m, c.settings) for m in files],
        "history": [{"version": h.version, "change_type": h.change_type, "changed_by": h.changed_by,
                     "data": h.data_json, "at": iso(h.created_at)} for h in history],
        "review_history": await reviews(session, ReviewEntity.CROP, crop.id),
        # added
        "farmer": farmer_summary(farmer),
        "can_review": crop.status == CropStatus.PENDING_REVIEW.value and crop.deleted_at is None,
        "can_approve": block is None, "approve_blocked_reason": block,
        "changes_since_approval": await changes_since_approval(session, crop, current_photos, cat),
        "review_fields": CROP_FIELD_LABELS,
    }


@router.get("/crops/{crop_id}/review-actions")
async def crop_review_actions(crop_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    crop = await _crop(session, crop_id)
    return {"items": await reviews(session, ReviewEntity.CROP, crop.id)}


@router.post("/crops/{crop_id}/review")
async def review_crop(crop_id: uuid.UUID, body: ReviewDecision, actor: User = Depends(ops_staff),
                      session: AsyncSession = Depends(get_session)):
    crop = await _crop(session, crop_id)
    farmer = await session.get(Farmer, crop.farmer_id)
    try:
        d = await R.review_crop(session, crop, farmer, ReviewAction(body.action), body.note, body.fields, actor,
                                body.expected_updated_at)
    except R.ReviewError as e:
        raise review_error(e) from None
    return {"crop_id": str(crop.id), "status": d.status, "notification": "queued",
            "review_action_id": str(d.review_action.id), "notification_id": str(d.notification.id),
            "updated_at": iso(crop.updated_at)}
