"""Ops review decisions on farmers and crops: status change, audit log row, WhatsApp notification.

Only the admin API (ADMIN_API_KEY) calls this. Nothing is ever approved automatically.
"""
from __future__ import annotations

import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.database import utcnow
from app.enums import CropStatus, FarmerStatus, ReviewAction, ReviewEntity
from app.models import CropRegistration, Farmer, ReviewActionLog
from app.schemas.conversation import Button, Reply
from app.services.whatsapp_service import payloads_for_reply
from app.workflows import crop_catalog, crop_flow, farmer_flow
from app.workflows import messages as M

log = logging.getLogger("ezina.review")

FARMER_RESULT = {
    ReviewAction.APPROVE: FarmerStatus.APPROVED,
    ReviewAction.REJECT: FarmerStatus.REJECTED,
    ReviewAction.REQUEST_INFO: FarmerStatus.NEEDS_INFO,
}
CROP_RESULT = {
    ReviewAction.APPROVE: CropStatus.APPROVED,
    ReviewAction.REJECT: CropStatus.REJECTED,
    ReviewAction.REQUEST_INFO: CropStatus.NEEDS_INFO,
}


class ReviewError(ValueError):
    """The decision can't be made (wrong status, missing note or fields). `status_code` for the API."""

    def __init__(self, message: str, status_code: int = 409):
        super().__init__(message)
        self.status_code = status_code


def _check(action: ReviewAction, note: str | None, fields: list[str] | None, known: dict) -> list[str] | None:
    if action == ReviewAction.REQUEST_INFO:
        if not fields:
            raise ReviewError("request_info needs at least one field to update", 422)
        bad = [f for f in fields if f not in known]
        if bad:
            raise ReviewError(f"unknown fields: {', '.join(bad)} (allowed: {', '.join(known)})", 422)
        return list(dict.fromkeys(fields))
    if action == ReviewAction.REJECT and not (note or "").strip():
        raise ReviewError("a rejection needs a note (the reason is sent to the farmer)", 422)
    return None


async def review_farmer(session: AsyncSession, c, farmer: Farmer, action: ReviewAction, note: str | None,
                        fields: list[str] | None, ops_user: str | None) -> str | None:
    if farmer.status != FarmerStatus.PENDING_REVIEW:
        raise ReviewError(f"farmer is {farmer.status}; only pending_review can be reviewed")
    fields = _check(action, note, fields, farmer_flow.GROUPS)
    if fields and "organization" in fields and farmer.farmer_type in (None, "individual"):
        raise ReviewError("an individual farmer has no organization details", 422)
    status = FARMER_RESULT[action]
    farmer.status, farmer.review_note, farmer.review_requested_fields = status.value, note, fields
    farmer.reviewed_by, farmer.reviewed_at = ops_user, utcnow()
    session.add(ReviewActionLog(entity_type=ReviewEntity.FARMER.value, entity_id=farmer.id, action=action.value,
                                note=note, requested_fields=fields, ops_user_id=ops_user))
    await session.flush()
    log.info("farmer reviewed", extra={"farmer_id": str(farmer.id), "action": action.value})

    s = c.settings
    text = M.farmer_decision_text(status, note, fields)
    if status == FarmerStatus.APPROVED:
        reply = Reply(text, buttons=[Button(M.BTN_MENU_REGISTER_CROP, "Register a crop"),
                                     Button(M.BTN_MENU_MY_CROPS, "My crops")])
        tpl = _template(s, s.whatsapp_template_farmer_approved, [], [M.BTN_MENU_REGISTER_CROP])
    elif status == FarmerStatus.REJECTED:
        reply = Reply(text, buttons=[Button(M.BTN_REAPPLY, "Re-apply")])
        tpl = _template(s, s.whatsapp_template_farmer_rejected, [note or ""], [])
    else:
        reply = Reply(text, buttons=[Button(M.BTN_FARMER_UPDATE, "Update details")])
        tpl = _template(s, s.whatsapp_template_farmer_needs_info, [note or "-"], [M.BTN_FARMER_UPDATE])
    return await _notify(session, c, farmer, reply, tpl)


async def review_crop(session: AsyncSession, c, crop: CropRegistration, farmer: Farmer, action: ReviewAction,
                      note: str | None, fields: list[str] | None, ops_user: str | None) -> str | None:
    if crop.deleted_at is not None:
        raise ReviewError("crop was deleted by the farmer")
    if crop.status != CropStatus.PENDING_REVIEW:
        raise ReviewError(f"crop is {crop.status}; only pending_review can be reviewed")
    if action == ReviewAction.APPROVE and farmer.status != FarmerStatus.APPROVED:
        raise ReviewError("the farmer is not approved")
    fields = _check(action, note, fields, crop_flow.GROUPS)
    status = CROP_RESULT[action]
    crop.status, crop.review_note, crop.review_requested_fields = status.value, note, fields
    crop.reviewed_by, crop.reviewed_at = ops_user, utcnow()
    session.add(ReviewActionLog(entity_type=ReviewEntity.CROP.value, entity_id=crop.id, action=action.value,
                                note=note, requested_fields=fields, ops_user_id=ops_user))
    await session.flush()
    log.info("crop reviewed", extra={"crop_id": str(crop.id), "action": action.value})

    s, name = c.settings, crop_catalog.display_name(crop.crop_id)
    text = M.crop_decision_text(status.value, name, note, fields)
    edit_id = f"{M.CROP_EDIT_PREFIX}{crop.id}"
    if status == CropStatus.APPROVED:
        reply = Reply(text, buttons=[Button(M.BTN_MENU_MY_CROPS, "My crops"), Button(M.BTN_MENU_REGISTER_CROP, "Register a crop")])
        tpl = _template(s, s.whatsapp_template_crop_approved, [name], [])
    elif status == CropStatus.REJECTED:
        reply = Reply(text, buttons=[Button(M.BTN_MENU_MY_CROPS, "My crops")])
        tpl = _template(s, s.whatsapp_template_crop_rejected, [name, note or ""], [])
    else:  # the quick reply opens this crop for editing (only the requested fields)
        reply = Reply(text, buttons=[Button(edit_id, "Edit crop")])
        tpl = _template(s, s.whatsapp_template_crop_needs_info, [name, note or "-"], [edit_id])
    return await _notify(session, c, farmer, reply, tpl)


def _template(s, name: str, params: list[str], buttons: list[str]) -> dict | None:
    if not name:
        return None
    return {"name": name, "language": s.whatsapp_template_language, "params": params, "buttons": buttons}


async def _notify(session: AsyncSession, c, farmer: Farmer, reply: Reply, tpl: dict | None) -> str | None:
    """Queue and send now: interactive inside the 24h window, otherwise the approved template (or fail visibly)."""
    if farmer.opted_out or farmer.deleted_at is not None:
        return "not_sent: opted_out"
    (payload,) = payloads_for_reply(farmer.wa_id, reply)[:1]
    row = await c.whatsapp.queue(session, wa_id=farmer.wa_id, farmer_id=farmer.id, payload=payload,
                                 fallback_template=tpl)
    await c.whatsapp.deliver(session, row)
    if row.error:
        return f"{row.status}: {row.error}"
    return f"sent:{row.type}" if row.status == "sent" else row.status
