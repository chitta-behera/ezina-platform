"""WhatsApp notifications for Ops review decisions, sent from the `review_notifications` outbox.

ezina-core records each decision (farmer / crop status, `review_actions` row) and, in the same transaction, a
`review_notifications` row with status `pending`. This worker (started with the app, every NOTIFY_POLL_SECONDS):

1. claims due rows (`FOR UPDATE SKIP LOCKED`, then a short lease on `next_attempt_at`), so two instances never take
   the same row;
2. builds the message for the decision — interactive inside the 24h window, the approved Meta template outside it —
   and sends it through the normal outbox (`messages`, `WhatsAppService.queue/deliver`);
3. marks the row `sent`, `skipped` (opted out / deleted farmer: nothing to send), or schedules a retry with
   exponential backoff; after NOTIFY_MAX_ATTEMPTS, or when it can never be sent (outside the window and no template
   configured), it is `failed` and logged. The review itself is never undone.

The texts and buttons are the same as before the review API moved to ezina-core.

A second pass does the same for `farmer_match_notifications` (buyer matches, also written by ezina-core): a
`match_found` message with Interested / Not interested buttons (`match_yes_<id>` / `match_no_<id>`, answered through
ezina-core's internal API by the conversation service) and a `match_connected` message with the buyer's contact.
Before a `match_found` message is sent, the crop and the farmer are checked again (buyer-visible); if not, the row is
`skipped`. The payload is already privacy-filtered by ezina-core; this module only words it.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import timedelta

from sqlalchemy import select

from app.database import advisory_xact_lock, utcnow
from app.enums import CropStatus, DeliveryStatus, FarmerStatus, ReviewAction
from app.logging_config import mask_phone
from app.models import CropRegistration, Farmer, FarmerMatchNotification, ReviewNotification
from app.services.crop_service import buyer_visible_crops
from app.schemas.conversation import Button, Reply
from app.services.whatsapp_service import payloads_for_reply
from app.workflows import crop_catalog
from app.workflows import messages as M

log = logging.getLogger("ezina.review_notifier")

FARMER_RESULT = {ReviewAction.APPROVE: FarmerStatus.APPROVED, ReviewAction.REJECT: FarmerStatus.REJECTED,
                 ReviewAction.REQUEST_INFO: FarmerStatus.NEEDS_INFO}
CROP_RESULT = {ReviewAction.APPROVE: CropStatus.APPROVED, ReviewAction.REJECT: CropStatus.REJECTED,
               ReviewAction.REQUEST_INFO: CropStatus.NEEDS_INFO}
NO_TEMPLATE = "outside_24h_window_no_template"


def _template(s, name: str, params: list[str], buttons: list[str]) -> dict | None:
    if not name:
        return None
    return {"name": name, "language": s.whatsapp_template_language, "params": params, "buttons": buttons}


def farmer_message(s, action: ReviewAction, note: str | None, fields: list[str] | None) -> tuple[Reply, dict | None]:
    status = FARMER_RESULT[action]
    text = M.farmer_decision_text(status, note, fields)
    if status == FarmerStatus.APPROVED:
        reply = Reply(text, buttons=[Button(M.BTN_MENU_REGISTER_CROP, "Register a crop"),
                                     Button(M.BTN_MENU_MY_CROPS, "My crops")])
        return reply, _template(s, s.whatsapp_template_farmer_approved, [], [M.BTN_MENU_REGISTER_CROP])
    if status == FarmerStatus.REJECTED:
        reply = Reply(text, buttons=[Button(M.BTN_REAPPLY, "Re-apply")])
        return reply, _template(s, s.whatsapp_template_farmer_rejected, [note or ""], [])
    reply = Reply(text, buttons=[Button(M.BTN_FARMER_UPDATE, "Update details")])
    return reply, _template(s, s.whatsapp_template_farmer_needs_info, [note or "-"], [M.BTN_FARMER_UPDATE])


def crop_message(s, crop: CropRegistration, action: ReviewAction, note: str | None,
                 fields: list[str] | None) -> tuple[Reply, dict | None]:
    status, name = CROP_RESULT[action], crop_catalog.display_name(crop.crop_id)
    text = M.crop_decision_text(status.value, name, note, fields)
    edit_id = f"{M.CROP_EDIT_PREFIX}{crop.id}"
    if status == CropStatus.APPROVED:
        reply = Reply(text, buttons=[Button(M.BTN_MENU_MY_CROPS, "My crops"),
                                     Button(M.BTN_MENU_REGISTER_CROP, "Register a crop")])
        return reply, _template(s, s.whatsapp_template_crop_approved, [name], [])
    if status == CropStatus.REJECTED:
        reply = Reply(text, buttons=[Button(M.BTN_MENU_MY_CROPS, "My crops")])
        return reply, _template(s, s.whatsapp_template_crop_rejected, [name, note or ""], [])
    # the quick reply opens this crop for editing (only the requested fields)
    reply = Reply(text, buttons=[Button(edit_id, "Edit crop")])
    return reply, _template(s, s.whatsapp_template_crop_needs_info, [name, note or "-"], [edit_id])


def match_message(s, n: FarmerMatchNotification) -> tuple[Reply, dict | None]:
    p = n.payload or {}
    if n.kind == "match_connected":
        reply = Reply(M.match_connected_text(p), buttons=[Button(M.BTN_MENU_MY_CROPS, "My crops")])
        return reply, _template(s, s.whatsapp_template_match_connected,
                                [p.get("crop") or "-", p.get("buyer_name") or "-", p.get("company") or "-",
                                 p.get("phone") or "-"], [])
    yes, no = f"{M.MATCH_YES_PREFIX}{n.match_id}", f"{M.MATCH_NO_PREFIX}{n.match_id}"
    reply = Reply(M.match_found_text(p), buttons=[Button(yes, "Interested"), Button(no, "Not interested")])
    params = [p.get(k) or "-" for k in ("crop_variety", "buyer", "quantity", "price", "delivery", "district")]
    return reply, _template(s, s.whatsapp_template_match_found, params, [yes, no])


class ReviewNotifier:
    def __init__(self, container):
        self.c = container
        self._task: asyncio.Task | None = None

    # -- lifecycle
    def start(self) -> None:
        if self._task is None and self.c.settings.notify_enabled:
            self._task = asyncio.create_task(self._run(), name="review-notifier")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def _run(self) -> None:
        while True:
            try:
                while await self.process_due():  # drain, then wait
                    pass
            except asyncio.CancelledError:
                raise
            except Exception:  # never let the loop die
                log.exception("review notifier pass failed")
            await asyncio.sleep(self.c.settings.notify_poll_seconds)

    # -- work
    async def process_due(self, limit: int = 20) -> int:
        """Send the due notifications (review decisions, then buyer matches); returns how many were taken."""
        ids = await self._claim(ReviewNotification, limit)
        for nid in ids:
            await self._process(ReviewNotification, nid)
        mids = await self._claim(FarmerMatchNotification, limit)
        for nid in mids:
            await self._process(FarmerMatchNotification, nid)
        return len(ids) + len(mids)

    async def _claim(self, model, limit: int) -> list:
        s = self.c.settings
        async with self.c.db.sessionmaker() as session, session.begin():
            now = utcnow()
            rows = (await session.execute(
                select(model)
                .where(model.status == "pending", model.next_attempt_at <= now)
                .order_by(model.next_attempt_at, model.created_at)
                .limit(limit)
                .with_for_update(skip_locked=True)
            )).scalars().all()
            for n in rows:  # lease: another instance won't take it again before we are done (or crashed)
                n.next_attempt_at = now + timedelta(seconds=s.notify_claim_seconds)
            return [n.id for n in rows]

    async def _process(self, model, nid) -> None:
        s = self.c.settings
        try:
            async with self.c.db.sessionmaker() as session, session.begin():
                n = await session.get(model, nid)
                if n is None or n.status != "pending":
                    return
                await (self._send_match(session, n) if model is FarmerMatchNotification else self._send(session, n))
        except Exception as e:  # unexpected (e.g. database): retry later
            log.exception("notification failed", extra={"notification": str(nid), "table": model.__tablename__})
            async with self.c.db.sessionmaker() as session, session.begin():
                n = await session.get(model, nid)
                if n is not None and n.status == "pending":
                    n.attempts = (n.attempts or 0) + 1
                    self._retry_or_fail(n, f"{type(e).__name__}: {str(e)[:300]}", s)

    async def _send(self, session, n: ReviewNotification) -> None:
        s = self.c.settings
        action = ReviewAction(n.action)
        crop = None
        if n.entity_type == "crop":
            crop = await session.get(CropRegistration, n.entity_id)
            farmer = await session.get(Farmer, crop.farmer_id) if crop else None
        else:
            farmer = await session.get(Farmer, n.entity_id)
        if farmer is None or (n.entity_type == "crop" and crop is None):
            n.status, n.result, n.last_error = "skipped", "skipped:not_found", None
            return
        if farmer.opted_out or farmer.deleted_at is not None:
            n.status, n.result = "skipped", "skipped:opted_out"
            log.info("review notification skipped: opted out", extra={"notification": str(n.id)})
            return
        await advisory_xact_lock(session, f"farmer:{farmer.wa_id}")  # same order as the farmer's own messages
        reply, tpl = (crop_message(s, crop, action, n.note, n.requested_fields) if crop is not None
                      else farmer_message(s, action, n.note, n.requested_fields))
        await self._deliver(session, n, farmer, reply, tpl)

    async def _send_match(self, session, n: FarmerMatchNotification) -> None:
        farmer = await session.get(Farmer, n.farmer_id)
        if farmer is None or farmer.opted_out or farmer.deleted_at is not None:
            n.status, n.result = "skipped", "skipped:opted_out" if farmer is not None else "skipped:not_found"
            return
        if n.kind == "match_found":  # re-check: the crop may have been edited or deleted since ezina-core queued it
            visible = (await session.execute(
                buyer_visible_crops().where(CropRegistration.id == n.crop_registration_id))).scalar_one_or_none()
            if visible is None:
                n.status, n.result = "skipped", "skipped:not_eligible"
                log.info("match notification skipped: crop or farmer no longer eligible",
                         extra={"notification": str(n.id)})
                return
        await advisory_xact_lock(session, f"farmer:{farmer.wa_id}")
        reply, tpl = match_message(self.c.settings, n)
        await self._deliver(session, n, farmer, reply, tpl)

    async def _deliver(self, session, n, farmer: Farmer, reply: Reply, tpl: dict | None) -> None:
        s = self.c.settings
        (payload,) = payloads_for_reply(farmer.wa_id, reply)[:1]
        row = await self.c.whatsapp.queue(session, wa_id=farmer.wa_id, farmer_id=farmer.id, payload=payload,
                                          fallback_template=tpl)
        await self.c.whatsapp.deliver(session, row)
        n.attempts, n.message_id = (n.attempts or 0) + 1, row.id
        if row.status == DeliveryStatus.SENT:
            n.status, n.result, n.sent_at, n.last_error = "sent", f"sent:{row.type}", utcnow(), None
            log.info("review notification sent", extra={"notification": str(n.id), "type": row.type})
        elif row.error == NO_TEMPLATE:  # can never be sent until a template is configured: don't retry
            n.status, n.result, n.last_error = "failed", "failed:no_template", row.error
            log.error("review notification not sent: outside the 24h window and no template configured",
                      extra={"notification": str(n.id), "to": mask_phone(farmer.wa_id)})
        else:
            self._retry_or_fail(n, row.error or row.status, s)

    @staticmethod
    def _retry_or_fail(n, error: str, s) -> None:
        n.last_error = (error or "")[:500]
        if (n.attempts or 0) >= s.notify_max_attempts:
            n.status, n.result = "failed", "failed:gave_up"
            log.error("review notification failed, giving up", extra={"notification": str(n.id),
                                                                       "attempts": n.attempts})
            return
        delay = min(s.notify_retry_base_seconds * 2 ** max((n.attempts or 1) - 1, 0), s.notify_retry_max_seconds)
        n.next_attempt_at = utcnow() + timedelta(seconds=delay)
        log.warning("review notification failed, will retry", extra={"notification": str(n.id),
                                                                      "attempts": n.attempts, "in_seconds": delay})
