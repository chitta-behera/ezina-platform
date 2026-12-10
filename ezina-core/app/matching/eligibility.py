"""THE eligibility rules for matching. Every query, API and notification that needs "may this pair be matched /
shown / notified" uses these, never its own conditions.

- crop registration: approved, not deleted; its farmer approved and not deleted (`buyer_visible_crops`)
- buying request: active, not past `expires_at`; its buyer verified (= approved) with an active account
  (`active_buying_requests`)
"""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Select
from sqlalchemy.ext.asyncio import AsyncSession

from app.buying.models import BuyingRequest
from app.buying.models import RequestStatus as RS
from app.buying.queries import active_buying_requests
from app.database import aware, utcnow
from app.models import Buyer, BuyerStatus, User
from ezina_domain.enums import CropStatus, FarmerStatus
from ezina_domain.models import CropRegistration, Farmer
from ezina_domain.queries import buyer_visible_crops


def eligible_crop_registrations() -> Select:
    return buyer_visible_crops()


def eligible_buying_requests(now: datetime | None = None) -> Select:
    return active_buying_requests(now)


async def crop_ineligible_reason(session: AsyncSession, crop_id: uuid.UUID) -> str | None:
    """None when eligible; otherwise why not (for `status_reason`)."""
    if (await session.execute(eligible_crop_registrations().where(CropRegistration.id == crop_id))).first():
        return None
    crop = await session.get(CropRegistration, crop_id)
    if crop is None or crop.deleted_at is not None:
        return "The farmer deleted the crop."
    if crop.status != CropStatus.APPROVED.value:
        return {"pending_review": "The farmer edited the crop (back in review).",
                "rejected": "The crop was rejected."}.get(crop.status, f"The crop is {crop.status.replace('_', ' ')}.")
    farmer = await session.get(Farmer, crop.farmer_id)
    if farmer is None or farmer.deleted_at is not None:
        return "The farmer's account was deleted."
    if farmer.status != FarmerStatus.APPROVED.value:
        return f"The farmer is no longer approved ({farmer.status.replace('_', ' ')})."
    return "The crop is not eligible."


async def request_ineligible_reason(session: AsyncSession, request_id: uuid.UUID,
                                    now: datetime | None = None) -> tuple[str | None, bool]:
    """(reason or None, expired?)"""
    now = now or utcnow()
    if (await session.execute(eligible_buying_requests(now).where(BuyingRequest.id == request_id))).first():
        return None, False
    r = await session.get(BuyingRequest, request_id)
    if r is None:
        return "The buying request was removed.", False
    if r.status == RS.EXPIRED.value or (r.status == RS.ACTIVE.value and r.expires_at and aware(r.expires_at) <= now):
        return "The buying request expired.", True
    if r.status != RS.ACTIVE.value:
        return {"paused": "The buyer paused the request.", "cancelled": "The buyer cancelled the request.",
                "pending_review": "The buyer edited the request (back in review).",
                "needs_info": "The request needs changes."}.get(r.status, f"The request is {r.status}."), False
    b, u = await session.get(Buyer, r.buyer_id), await session.get(User, r.buyer_id)
    if b is None or b.status != BuyerStatus.VERIFIED.value or u is None or not u.is_active:
        return "The buyer is no longer verified.", False
    return "The buying request is not eligible.", False


async def pair_ineligible_reason(session: AsyncSession, crop_id: uuid.UUID, request_id: uuid.UUID,
                                 now: datetime | None = None) -> tuple[str | None, bool]:
    """(reason or None, expired?) for a match."""
    reason, expired = await request_ineligible_reason(session, request_id, now)
    if reason:
        return reason, expired
    return await crop_ineligible_reason(session, crop_id), False


async def eligible_pair_ids(session: AsyncSession, now: datetime | None = None) -> tuple[set, set]:
    """(eligible crop ids, eligible request ids): for sweeping many matches at once."""
    crops = {r[0] for r in (await session.execute(
        eligible_crop_registrations().with_only_columns(CropRegistration.id)))}
    reqs = {r[0] for r in (await session.execute(
        eligible_buying_requests(now).with_only_columns(BuyingRequest.id)))}
    return crops, reqs
