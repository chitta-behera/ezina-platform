"""Ops review decisions on farmers and crops (moved from ezina-connect's review_service).

One transaction per decision: the status change, the `review_actions` audit row (with the Ops user's id) and a
`review_notifications` outbox row. ezina-connect sends the WhatsApp message from the outbox after the commit, and
retries it if sending fails; the decision is never rolled back because of WhatsApp.

Concurrency: the status change is a compare-and-swap (`UPDATE ... WHERE status = 'pending_review'`, for crops also
the version the reviewer saw and not deleted), so of two reviewers acting at once exactly one succeeds and the other
gets a conflict. On PostgreSQL the farmer's advisory lock (`farmer:<wa_id>`, the one ezina-connect's WhatsApp flows
take) also serialises the decision with the farmer's own edits. A reviewer who loaded the record before it changed
(`expected_updated_at`) gets the same conflict.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import User
from ezina_domain.database import advisory_xact_lock, utcnow
from ezina_domain.enums import CropStatus, FarmerStatus, ReviewAction, ReviewEntity
from ezina_domain.models import CropRegistration, Farmer, ReviewActionLog, ReviewNotification
from ezina_domain.review_fields import CROP_FIELD_LABELS, FARMER_FIELD_LABELS

log = logging.getLogger("ezina.core.review")

CONFLICT_MESSAGE = "This record was just updated by someone else. Reload to see the latest."
RESULT = {ReviewAction.APPROVE: "approved", ReviewAction.REJECT: "rejected", ReviewAction.REQUEST_INFO: "needs_info"}


class ReviewError(ValueError):
    """The decision can't be made. `status_code` and `code` for the API (conflict / invalid_status / ...)."""

    def __init__(self, message: str, status_code: int = 409, code: str = "invalid_status", field: str | None = None):
        super().__init__(message)
        self.status_code, self.code, self.field = status_code, code, field


@dataclass
class Decision:
    status: str
    review_action: ReviewActionLog
    notification: ReviewNotification


def iso(v) -> str | None:
    return v.isoformat() if v is not None else None


def _check(action: ReviewAction, note: str | None, fields: list[str] | None, known: dict) -> list[str] | None:
    note = (note or "").strip()
    if action == ReviewAction.REJECT and not note:
        raise ReviewError("Please give the reason (it is sent to the farmer).", 422, "note_required", "note")
    if action == ReviewAction.REQUEST_INFO:
        if not note:
            raise ReviewError("Please write a note saying what is needed (it is sent to the farmer).", 422,
                              "note_required", "note")
        if not fields:
            raise ReviewError("Choose at least one thing the farmer must update.", 422, "fields_required", "fields")
        bad = [f for f in fields if f not in known]
        if bad:
            raise ReviewError(f"unknown fields: {', '.join(bad)} (allowed: {', '.join(known)})", 422,
                              "unknown_fields", "fields")
        return list(dict.fromkeys(fields))
    return None


def _stale(row, expected_updated_at: str | None) -> bool:
    return bool(expected_updated_at) and iso(row.updated_at) != expected_updated_at


async def _record(session: AsyncSession, entity: ReviewEntity, entity_id, action: ReviewAction, note: str | None,
                  fields: list[str] | None, actor: User) -> tuple[ReviewActionLog, ReviewNotification]:
    act = ReviewActionLog(entity_type=entity.value, entity_id=entity_id, action=action.value, note=note,
                          requested_fields=fields, ops_user_id=str(actor.id))
    session.add(act)
    await session.flush()
    notif = ReviewNotification(review_action_id=act.id, entity_type=entity.value, entity_id=entity_id,
                               action=action.value, note=note, requested_fields=fields, status="pending",
                               attempts=0, next_attempt_at=utcnow())
    session.add(notif)
    await session.flush()
    return act, notif


async def _matching_after(session: AsyncSession, entity: str, entity_id, status: str) -> None:
    """Approved: queue matching (done by the job, not in this request). Otherwise: close its open matches."""
    from app.matching import engine
    if status == "approved":
        await engine.trigger(session, entity, entity_id, f"{entity}_approved")
    elif entity == "crop":
        await engine.invalidate_for(session, f"The crop is {status.replace('_', ' ')}.", crop_id=entity_id)
    else:
        await engine.invalidate_for(session, f"The farmer is {status.replace('_', ' ')}.", farmer_id=entity_id)


async def review_farmer(session: AsyncSession, farmer: Farmer, action: ReviewAction, note: str | None,
                        fields: list[str] | None, actor: User, expected_updated_at: str | None = None) -> Decision:
    await advisory_xact_lock(session, f"farmer:{farmer.wa_id}")
    await session.refresh(farmer)
    if farmer.deleted_at is not None:
        raise ReviewError("farmer not found", 404, "not_found")
    if _stale(farmer, expected_updated_at):
        raise ReviewError(CONFLICT_MESSAGE, 409, "conflict")
    if farmer.status != FarmerStatus.PENDING_REVIEW:
        raise ReviewError(f"farmer is {farmer.status}; only pending_review can be reviewed")
    note = (note or "").strip() or None
    fields = _check(action, note, fields, FARMER_FIELD_LABELS)
    if fields and "organization" in fields and farmer.farmer_type in (None, "individual"):
        raise ReviewError("an individual farmer has no organization details", 422, "unknown_fields", "fields")
    status = RESULT[action]
    now = utcnow()
    res = await session.execute(
        update(Farmer)
        .where(Farmer.id == farmer.id, Farmer.status == FarmerStatus.PENDING_REVIEW.value, Farmer.deleted_at.is_(None))
        .values(status=status, review_note=note, review_requested_fields=fields, reviewed_by=str(actor.id),
                reviewed_at=now, updated_at=now)
        .execution_options(synchronize_session=False)
    )
    if res.rowcount != 1:  # someone else decided first
        raise ReviewError(CONFLICT_MESSAGE, 409, "conflict")
    act, notif = await _record(session, ReviewEntity.FARMER, farmer.id, action, note, fields, actor)
    await session.refresh(farmer)
    await _matching_after(session, "farmer", farmer.id, status)
    log.info("farmer reviewed", extra={"farmer_id": str(farmer.id), "action": action.value, "by": str(actor.id)})
    return Decision(status, act, notif)


async def review_crop(session: AsyncSession, crop: CropRegistration, farmer: Farmer, action: ReviewAction,
                      note: str | None, fields: list[str] | None, actor: User,
                      expected_updated_at: str | None = None) -> Decision:
    await advisory_xact_lock(session, f"farmer:{farmer.wa_id}")
    await session.refresh(crop)
    await session.refresh(farmer)
    if _stale(crop, expected_updated_at):
        raise ReviewError(CONFLICT_MESSAGE, 409, "conflict")
    if crop.deleted_at is not None:
        raise ReviewError("crop was deleted by the farmer")
    if crop.status != CropStatus.PENDING_REVIEW:
        raise ReviewError(f"crop is {crop.status}; only pending_review can be reviewed")
    if action == ReviewAction.APPROVE and farmer.status != FarmerStatus.APPROVED:
        raise ReviewError("the farmer is not approved", 409, "farmer_not_approved")
    note = (note or "").strip() or None
    fields = _check(action, note, fields, CROP_FIELD_LABELS)
    status = RESULT[action]
    now = utcnow()
    res = await session.execute(
        update(CropRegistration)
        .where(CropRegistration.id == crop.id, CropRegistration.status == CropStatus.PENDING_REVIEW.value,
               CropRegistration.version == crop.version, CropRegistration.deleted_at.is_(None))
        .values(status=status, review_note=note, review_requested_fields=fields, reviewed_by=str(actor.id),
                reviewed_at=now, updated_at=now)
        .execution_options(synchronize_session=False)
    )
    if res.rowcount != 1:
        raise ReviewError(CONFLICT_MESSAGE, 409, "conflict")
    act, notif = await _record(session, ReviewEntity.CROP, crop.id, action, note, fields, actor)
    await session.refresh(crop)
    await _matching_after(session, "crop", crop.id, status)
    log.info("crop reviewed", extra={"crop_id": str(crop.id), "action": action.value, "by": str(actor.id)})
    return Decision(status, act, notif)
