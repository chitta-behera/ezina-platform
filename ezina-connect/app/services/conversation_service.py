"""ConversationService: one inbound message -> state changes + queued outbound replies.

Rules of the road:
  * Python owns the workflow: routing by farmer status (workflows/routing.py), the step order and every answer
    check (workflows/farmer_flow.py, workflows/crop_flow.py). Claude is only asked about free text at the main menu.
  * Replies are written to the outbox (messages table, status=queued) inside the same transaction as the
    state change; the processor sends them after commit.
  * Anything unexpected (wrong message type, text where a button is expected, a stale button) re-asks the current
    question: a step is never skipped.
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
import uuid
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import aware, utcnow
from app.enums import (
    FaceCheckStatus,
    FarmerStatus,
    Flow,
    IdentityDocStatus,
    IdentityKind,
    Intent,
    MediaOwner,
    MediaPurpose,
    NameCheckStatus,
    Step,
)
from app.logging_config import mask_phone
from app.models import ConversationSession, Farmer, IdentityDocument, Media, Message
from app.schemas.conversation import Button, CropDraft, Draft, FlowState, ListRow, Reply
from app.workflows.phone_country import country_from_phone
from ezina_domain import countries
from app.services import crop_service, farmer_service
from app.services.claude_service import ClaudeContext
from app.services.core_client import CoreError
from app.services.container import Container
from app.services.identity_service import IdentityRejected
from app.services.media_service import MediaRejected
from app.services.whatsapp_service import payloads_for_reply
from app.workflows import crop_catalog, crop_flow, farmer_flow, identity_flow, reply_guard, routing, validators
from app.workflows import messages as M
from app.workflows.validators import ValidationFailure

log = logging.getLogger("ezina.conversation")

YES_WORDS = {"yes", "y", "yeah", "yep", "ok", "okay", "sure", "agree", "i agree", "yes i agree", "confirm", "correct",
             "yes please", "ndio"}
NO_WORDS = {"no", "n", "nope", "not now", "no thanks", "hapana"}
BACK_WORDS = {"back", "go back", "previous", "rudi"}
SKIP_WORDS = {"skip", "skip for now", "later", "send later"}
CANCEL_WORDS = {"cancel", "stop registration", "quit", "exit"}
OPT_OUT_WORDS = {"stop", "unsubscribe", "opt out", "optout", "stop messages", "stop messaging"}
OPT_IN_WORDS = {"start", "subscribe", "unstop"}
MENU_WORDS = {"menu", "main menu", "hi", "hello", "hey", "habari", "jambo", "home"}
FLOW_MENU_WORDS = {"menu", "main menu"}  # typed inside a flow: leave it (crop flows) or explain (registration)
CROPS_PAGE_SIZE = 8
FARMER_FLOWS = {Flow.FARMER_REGISTRATION, Flow.FARMER_UPDATE}
CROP_FLOWS = {Flow.CROP_REGISTRATION, Flow.CROP_EDIT}
CROP_ACTION_PREFIXES = (M.CROP_VIEW_PREFIX, M.CROPS_PAGE_PREFIX, M.CROP_EDIT_PREFIX, M.CROP_DELETE_PREFIX,
                        M.CROP_DELETE_YES_PREFIX)
CROP_ACTION_IDS = {M.BTN_MENU_REGISTER_CROP, M.BTN_MENU_MY_CROPS, M.BTN_CROP_DELETE_NO}


@dataclass
class Turn:
    """One inbound message being handled. Every draft put on it gets the farmer's country (see `__setattr__`)."""

    sess: ConversationSession
    farmer: Farmer | None
    msg: Message
    content: dict
    wa_id: str
    draft: Draft  # farmer flows (and identity handling)
    crop: CropDraft  # crop flows
    returning: bool = False  # came back after a long pause in an unfinished registration

    def __setattr__(self, name: str, value) -> None:
        if name in ("draft", "crop") and value is not None:
            stamp_country(value, self.wa_id)
        object.__setattr__(self, name, value)


def stamp_country(state: FlowState, wa_id: str) -> None:
    """The farmer's registration country (and, for a farmer draft, the ID country), unless already set."""
    if not state.country:
        state.country = countries.farmer_profile(country_from_phone(wa_id)).country
    if isinstance(state, Draft):
        # the ID country is the number's own country (not the wording fallback): ZM → NRC, IN → Aadhaar, BW → Omang;
        # a country without ID documents gets the generic photo ID. Drafts saved before this fix (an Indian number
        # with the Kenyan ID) are corrected while no ID photo has been accepted yet.
        own = (country_from_phone(wa_id) or "").upper()
        if state.id_country != own and not (state.id_front_doc or state.id_received):
            if state.id_country:
                state.id_type, state.id_back_required = None, False
            state.id_country = own


def _norm(text: str) -> str:
    return re.sub(r"[\s.!,]+$", "", re.sub(r"\s+", " ", (text or "").strip().lower()))


class ConversationService:
    def __init__(self, session: AsyncSession, c: Container):
        self.session, self.c, self.s = session, c, c.settings

    # ================================================================== entry
    async def process(self, msg: Message) -> None:
        content = msg.content or {}
        sess = await self._get_session(msg.wa_id)
        farmer = await farmer_service.get_farmer(self.session, msg.wa_id)
        if farmer is not None:
            msg.farmer_id = farmer.id
            if content.get("profile_name") and farmer.profile_name != content["profile_name"]:
                farmer.profile_name = content["profile_name"]
        ts = aware(msg.wa_timestamp) or utcnow()

        # 24h service window is anchored on the farmer's latest inbound message
        if sess.last_inbound_at is None or ts > aware(sess.last_inbound_at):
            sess.last_inbound_at = ts
        last_done = aware(sess.last_processed_wa_ts)
        if last_done and ts < last_done:
            log.info("stale (out-of-order) message ignored", extra={"farmer": mask_phone(msg.wa_id)})
            return
        sess.last_processed_wa_ts = ts
        gap = utcnow() - aware(sess.last_activity_at) if sess.last_activity_at else None
        sess.last_activity_at = utcnow()

        flow = sess.current_flow
        answers = sess.answers or {}
        t = Turn(
            sess, farmer, msg, content, msg.wa_id,
            Draft.model_validate(answers) if flow in FARMER_FLOWS else Draft(),
            CropDraft.model_validate(answers) if flow in CROP_FLOWS else CropDraft(),
        )
        t.returning = bool(
            gap and gap > timedelta(hours=self.s.resume_greeting_after_hours)
            and flow == Flow.FARMER_REGISTRATION and sess.current_step != Step.CONSENT
        )
        try:
            if msg.wa_message_id:
                await self.c.whatsapp.mark_read(msg.wa_message_id)
            await self._dispatch(t)
        finally:
            if t.sess.current_flow in FARMER_FLOWS:
                t.sess.answers = t.draft.model_dump(mode="json")
            elif t.sess.current_flow in CROP_FLOWS:
                t.sess.answers = t.crop.model_dump(mode="json")
            else:
                t.sess.answers = {}

    async def _get_session(self, phone: str) -> ConversationSession:
        sess = (
            await self.session.execute(select(ConversationSession).where(ConversationSession.phone == phone))
        ).scalar_one_or_none()
        if sess is None:
            sess = ConversationSession(phone=phone, answers={})
            self.session.add(sess)
            await self.session.flush()
        return sess

    async def _dispatch(self, t: Turn) -> None:
        mtype = t.msg.type
        text = (t.content.get("text") or "").strip()
        if t.farmer is not None and t.farmer.opted_out:
            if mtype == "text" and _norm(text) in OPT_IN_WORDS:
                t.farmer.opted_out, t.farmer.opted_out_at = False, None
                await self._send(t, Reply(M.OPTED_IN))
            return  # silence for opted-out farmers
        if t.sess.handoff:
            log.info("message during human handoff (bot silent)", extra={"farmer": mask_phone(t.wa_id)})
            return
        if mtype == "text" and _norm(text) in OPT_OUT_WORDS:
            return await self._opt_out(t)
        if not self.c.limiter.allow(t.wa_id):
            return await self._send(t, Reply(M.RATE_LIMITED))

        bid = t.content.get("button_id") if mtype in ("interactive", "button") else None
        if bid and bid.startswith((M.MATCH_YES_PREFIX, M.MATCH_NO_PREFIX)) and t.farmer is not None:
            return await self._match_answer(t, bid)  # works in and out of a flow; the flow is left as it was

        status = t.farmer.status if t.farmer else None
        if not routing.flow_allowed(t.sess.current_flow, status):  # e.g. a crop flow of a farmer no longer approved
            log.info("open flow dropped", extra={"flow": t.sess.current_flow, "status": status})
            self._clear_flow(t)
        if t.sess.current_flow:
            return await self._in_flow(t)
        await self._idle(t)

    async def _match_answer(self, t: Turn, bid: str) -> None:
        """Interested / Not interested on a buyer match: ezina-core records it (internal API), we only reply."""
        yes = bid.startswith(M.MATCH_YES_PREFIX)
        match_id = bid[len(M.MATCH_YES_PREFIX if yes else M.MATCH_NO_PREFIX):]
        try:
            uuid.UUID(match_id)
        except ValueError:
            return await self._send(t, Reply(M.MATCH_CLOSED))
        try:
            out = await self.c.core.farmer_response(match_id, t.wa_id, "interested" if yes else "not_interested")
        except CoreError as e:
            if e.status in (404, 409, 422):
                return await self._send(t, Reply(M.MATCH_CLOSED))
            return await self._send(t, Reply(M.MATCH_TRY_LATER))
        log.info("match answer recorded", extra={"farmer": mask_phone(t.wa_id), "status": out.get("status")})
        answered = out.get("farmer_response")
        if answered and answered != ("interested" if yes else "not_interested"):
            text = M.MATCH_ALREADY_ANSWERED
        elif not yes:
            text = M.MATCH_NOT_INTERESTED
        elif out.get("status") in ("both_interested", "connected"):
            text = M.MATCH_BOTH_INTERESTED
        else:
            text = M.MATCH_INTERESTED
        await self._send(t, Reply(text))

    # ================================================================== helpers
    async def _send(self, t: Turn, reply: Reply) -> None:
        for payload in payloads_for_reply(t.wa_id, reply):
            await self.c.whatsapp.queue(self.session, wa_id=t.wa_id, farmer_id=t.farmer.id if t.farmer else None,
                                        payload=payload)

    async def _send_now(self, t: Turn, reply: Reply) -> None:
        """A transient holding notice, sent immediately (the outbox only flushes after this turn's commit).

        It carries no state, so losing it is harmless; the real reply still goes through the outbox.
        """
        try:
            for payload in payloads_for_reply(t.wa_id, reply):
                await self.c.whatsapp.send_payload(payload)
        except Exception as e:
            log.warning("holding message not sent", extra={"error": type(e).__name__})

    def _clear_flow(self, t: Turn) -> None:
        t.sess.current_flow = t.sess.current_step = None
        t.sess.editing_entity_id = None
        t.draft, t.crop = Draft(), CropDraft()

    def _flow(self, t: Turn) -> Flow | None:
        return Flow(t.sess.current_flow) if t.sess.current_flow else None

    def _today(self) -> date:
        return utcnow().date()

    def _step(self, t: Turn) -> Step:
        """The current step, derived from the answers (CONSENT is the only step stored rather than derived)."""
        flow = self._flow(t)
        if flow in CROP_FLOWS:
            return crop_flow.next_step(t.crop)
        if flow == Flow.FARMER_REGISTRATION and t.farmer is None:
            return Step.CONSENT
        identity_flow.ensure_single_type(t.draft)
        return farmer_flow.next_step(t.draft)

    async def _ask(self, t: Turn, prefix: str | None = None) -> None:
        """Send the current question (the review summary when everything is answered)."""
        step = self._step(t)
        t.sess.current_step = step.value
        flow = self._flow(t)
        if flow in CROP_FLOWS:
            if step == Step.CROP_REVIEW:
                crop_flow.finish_edit(t.crop)
            reply = M.crop_step_reply(step, t.crop, today=self._today())
        elif step == Step.CONSENT:
            reply = M.consent_reply()
        else:
            if step == Step.REVIEW:
                farmer_flow.finish_edit(t.draft)
            if step == Step.COLLECT_SELFIE and identity_flow.challenge_expired(
                t.draft, utcnow(), self.s.selfie_challenge_ttl_minutes
            ):
                identity_flow.issue_challenge(t.draft, utcnow())  # first prompt, or the old challenge has expired
            reply = M.farmer_step_reply(step, t.draft)
        if prefix:
            reply.body = f"{prefix}\n\n{reply.body}"
        await self._send(t, reply)

    # ================================================================== no open flow: route by farmer status
    async def _idle(self, t: Turn) -> None:
        f = t.farmer
        route = routing.route_for(f.status if f else None)
        bid = t.content.get("button_id") if t.msg.type in ("interactive", "button") else None
        low = _norm(t.content.get("text") or "") if t.msg.type == "text" else ""
        is_crop_action = bool(bid) and (bid in CROP_ACTION_IDS or bid.startswith(CROP_ACTION_PREFIXES))

        if route == routing.Route.START_REGISTRATION:
            return await self._start_registration(t)
        if route == routing.Route.CONTINUE_REGISTRATION:  # a farmer record without an open flow: carry on
            t.sess.current_flow = Flow.FARMER_REGISTRATION.value
            return await self._ask(t)
        if route != routing.Route.MAIN_MENU and is_crop_action:  # server-side block on every crop action
            log.info("crop action blocked", extra={"farmer": mask_phone(t.wa_id), "status": f.status})
            await self._send(t, Reply(M.CROPS_BLOCKED))
        if route == routing.Route.UNDER_REVIEW:
            return await self._send(t, Reply(M.UNDER_REVIEW))
        if route == routing.Route.NEEDS_INFO:
            if bid == M.BTN_FARMER_UPDATE or low in {"update", "update details", "update my details"}:
                return await self._start_update(t, reapply=False)
            return await self._send(t, M.needs_info_reply(f.review_note, f.review_requested_fields or []))
        if route == routing.Route.REJECTED:
            if bid == M.BTN_REAPPLY or low in {"re-apply", "reapply", "apply again"}:
                return await self._start_update(t, reapply=True)
            return await self._send(t, M.rejected_reply(f.review_note))
        await self._menu(t, bid, low)

    async def _start_registration(self, t: Turn) -> None:
        t.sess.current_flow, t.sess.current_step = Flow.FARMER_REGISTRATION.value, Step.CONSENT.value
        t.draft = Draft()
        await self._send(t, M.consent_reply())

    async def _start_update(self, t: Turn, *, reapply: bool) -> None:
        """needs_info: only the requested field groups are asked again. Re-apply: every group may be edited."""
        f = t.farmer
        d = await farmer_service.draft_from_farmer(self.session, f, self.c.identity)
        if reapply:
            d.allowed_groups = None
        else:
            d.allowed_groups = [g for g in (f.review_requested_fields or []) if g in farmer_flow.GROUPS]
            for g in d.allowed_groups:
                farmer_flow.clear_group(d, g)
        t.draft = d
        t.sess.current_flow = Flow.FARMER_UPDATE.value
        await self._ask(t)

    # ================================================================== open flow
    async def _in_flow(self, t: Turn) -> None:
        mtype = t.msg.type
        if t.returning and not self._pending(t):
            self._set_pending(t, {"type": "resume"})
            return await self._send(t, M.resume_reply())
        if mtype in ("interactive", "button") and t.content.get("button_id"):
            return await self._flow_button(t, t.content["button_id"])
        if mtype == "text" or (mtype in ("interactive", "button") and t.content.get("text")):
            return await self._flow_text(t, (t.content.get("text") or "").strip())
        if self._pending(t):  # a yes/no or a choice is open: ask it again
            return await self._repeat_pending(t)
        if mtype in ("image", "document"):
            return await self._flow_media(t)
        if mtype == "location":
            return await self._flow_location(t)
        await self._ask(t, prefix=M.UNSUPPORTED_MEDIA)

    def _state(self, t: Turn) -> Draft | CropDraft:
        return t.crop if self._flow(t) in CROP_FLOWS else t.draft

    def _pending(self, t: Turn) -> dict | None:
        return self._state(t).pending

    def _set_pending(self, t: Turn, value: dict | None) -> None:
        self._state(t).pending = value

    async def _repeat_pending(self, t: Turn) -> None:
        p = self._pending(t) or {}
        kind = p.get("type")
        if kind == "cancel":
            return await self._send(t, M.cancel_confirm_reply(self._cancel_kind(t)))
        if kind == "resume":
            return await self._send(t, M.resume_reply())
        if kind == "edit_pick":
            return await self._show_edit_list(t)
        if kind == "confirm_planting":
            return await self._send(t, M.planting_warning_reply(date.fromisoformat(p["month"])))
        self._set_pending(t, None)
        await self._ask(t)

    # ------------------------------------------------------------------ navigation (buttons and typed words)
    async def _nav(self, t: Turn, action: str) -> bool:
        """back / skip / cancel. True when handled."""
        step = self._step(t)
        if action == "cancel":
            if step == Step.CONSENT:
                await self._decline_consent(t)
                return True
            self._set_pending(t, {"type": "cancel"})
            await self._send(t, M.cancel_confirm_reply(self._cancel_kind(t)))
            return True
        if action == "back":
            await self._back(t, step)
            return True
        if action == "skip":
            await self._skip(t, step)
            return True
        return False

    def _cancel_kind(self, t: Turn) -> str:
        return {Flow.FARMER_REGISTRATION: "farmer", Flow.FARMER_UPDATE: "update", Flow.CROP_REGISTRATION: "crop",
                Flow.CROP_EDIT: "crop_edit"}[self._flow(t)]

    async def _back(self, t: Turn, step: Step) -> None:
        flow = self._flow(t)
        if step == Step.CONSENT:
            return await self._send(t, M.consent_reply())
        if flow in CROP_FLOWS:
            c = t.crop
            if c.editing:  # Back while editing a field: keep the earlier answer
                restored = crop_flow.restore_edit(c)
                await self._drop_uploads(set(c.photo_ids) - set(restored.photo_ids))
                t.crop = restored
                return await self._ask(t)
            if step == Step.CROP_REVIEW and flow == Flow.CROP_EDIT:
                return await self._show_edit_list(t)
            prev = crop_flow.prev_step(c, step)
            if prev is None:
                return await self._ask(t, prefix=M.FIRST_QUESTION)
            crop_flow.clear_step(c, prev)
            if prev == Step.CROP_PHOTOS:  # the two photos are sent again together
                await self._drop_uploads(set(c.replaced_photo_ids) - await self._crop_photo_ids(t))
                c.replaced_photo_ids = [i for i in c.replaced_photo_ids if i in await self._crop_photo_ids(t)]
            return await self._ask(t)
        d = t.draft
        if d.editing:
            t.draft = farmer_flow.restore_edit(d)
            return await self._ask(t)
        if step == Step.REVIEW and flow == Flow.FARMER_UPDATE:
            return await self._show_edit_list(t)
        prev = farmer_flow.prev_step(d, step)
        if prev is None:
            return await self._ask(t, prefix=M.FIRST_QUESTION)
        farmer_flow.clear_step(d, prev)
        await self._ask(t)

    async def _skip(self, t: Turn, step: Step) -> None:
        if self._flow(t) in CROP_FLOWS:
            if crop_flow.apply_skip(t.crop, step):
                return await self._ask(t)
            return await self._ask(t, prefix=M.CANT_SKIP)
        d = t.draft
        if step in (Step.COLLECT_ID_DOCUMENT, Step.COLLECT_SELFIE) and d.editing:  # keep what was sent before
            t.draft = farmer_flow.restore_edit(d)
            return await self._ask(t)
        if step == Step.COLLECT_ID_DOCUMENT:
            d.name_choice_pending = d.name_awaiting = False
            d.name_check_doc = None
        if step == Step.COLLECT_SELFIE:
            d.face_choice_pending, d.face_check_doc = False, None
        if farmer_flow.apply_skip(d, step):
            return await self._ask(t)
        await self._ask(t, prefix=M.CANT_SKIP)

    async def _do_cancel(self, t: Turn) -> None:
        flow = self._flow(t)
        if flow == Flow.FARMER_REGISTRATION:
            if t.farmer is not None:
                await farmer_service.delete_in_progress(self.session, t.farmer, self.c.identity, self.c.media)
                t.sess.farmer_id, t.farmer = None, None
            self._clear_flow(t)
            return await self._send(t, Reply(M.FARMER_CANCELLED))
        if flow == Flow.FARMER_UPDATE:
            self._clear_flow(t)
            f = t.farmer
            follow = (M.needs_info_reply(f.review_note, f.review_requested_fields or [])
                      if f.status == FarmerStatus.NEEDS_INFO else M.rejected_reply(f.review_note))
            follow.body = f"{M.UPDATE_CANCELLED}\n\n{follow.body}"
            return await self._send(t, follow)
        kept = await self._crop_photo_ids(t)
        await self._drop_uploads(set(t.crop.photo_ids) - kept)
        text = M.CROP_CANCELLED if flow == Flow.CROP_REGISTRATION else M.CROP_EDIT_CANCELLED
        self._clear_flow(t)
        await self._send(t, M.menu_reply(text))

    async def _crop_photo_ids(self, t: Turn) -> set[str]:
        """The stored photos of the crop being edited (none for a new crop)."""
        if self._flow(t) != Flow.CROP_EDIT or not t.sess.editing_entity_id:
            return set()
        return {str(m.id) for m in await crop_service.photos(self.session, t.sess.editing_entity_id)}

    async def _drop_uploads(self, ids: set[str]) -> None:
        """Photos sent during a flow that are not kept (cancel, Back): removed, they were never submitted."""
        await self.c.media.hard_delete(self.session, [uuid.UUID(i) for i in ids])

    # ------------------------------------------------------------------ edit list (from the review)
    async def _show_edit_list(self, t: Turn) -> None:
        self._set_pending(t, {"type": "edit_pick"})
        if self._flow(t) in CROP_FLOWS:
            await self._send(t, M.edit_list_reply(crop_flow.edit_groups(t.crop), crop_flow.GROUP_LABELS))
        else:
            await self._send(t, M.edit_list_reply(farmer_flow.edit_groups(t.draft), farmer_flow.GROUP_LABELS))

    async def _edit_pick(self, t: Turn, group: str | None) -> None:
        crop = self._flow(t) in CROP_FLOWS
        groups = crop_flow.edit_groups(t.crop) if crop else farmer_flow.edit_groups(t.draft)
        if group is None:  # "Back to summary"
            self._set_pending(t, None)
            return await self._ask(t)
        if group not in groups:
            return await self._show_edit_list(t)
        self._set_pending(t, None)
        if crop:
            crop_flow.start_edit(t.crop, group)
        else:
            farmer_flow.start_edit(t.draft, group)
        await self._ask(t)

    def _group_from_text(self, t: Turn, low: str) -> str | None:
        crop = self._flow(t) in CROP_FLOWS
        labels = crop_flow.GROUP_LABELS if crop else farmer_flow.GROUP_LABELS
        groups = crop_flow.edit_groups(t.crop) if crop else farmer_flow.edit_groups(t.draft)
        for g in groups:
            if low in {g, labels[g].lower()}:
                return g
        if low.isdigit() and 1 <= int(low) <= len(groups):
            return groups[int(low) - 1]
        return None

    # ------------------------------------------------------------------ buttons
    async def _flow_button(self, t: Turn, bid: str) -> None:
        step = self._step(t)
        p = self._pending(t) or {}
        kind = p.get("type")
        nav = {M.BTN_BACK: "back", M.BTN_SKIP: "skip", M.BTN_CANCEL: "cancel"}

        if kind == "cancel":
            if bid in (M.BTN_CANCEL_YES, M.BTN_CANCEL_NO):
                self._set_pending(t, None)
                return await (self._do_cancel(t) if bid == M.BTN_CANCEL_YES else self._ask(t, prefix="Okay, let's continue."))
            return await self._repeat_pending(t)
        if kind == "resume":
            if bid == M.BTN_RESUME_CONTINUE:
                self._set_pending(t, None)
                return await self._ask(t)
            if bid == M.BTN_RESUME_RESTART:
                self._set_pending(t, None)
                return await self._restart(t)
            return await self._repeat_pending(t)
        if kind == "edit_pick":
            if bid == M.BTN_EDIT_DONE:
                return await self._edit_pick(t, None)
            if bid.startswith(M.EDIT_PREFIX):
                return await self._edit_pick(t, bid[len(M.EDIT_PREFIX):])
            if bid in nav:
                self._set_pending(t, None)
                return await self._nav(t, nav[bid])
            return await self._repeat_pending(t)
        if kind == "confirm_planting":
            self._set_pending(t, None)
            if bid == M.BTN_YES:
                crop_flow.set_planting(t.crop, date.fromisoformat(p["month"]))
            return await self._ask(t)

        if step == Step.CONSENT:
            if bid == M.BTN_CONSENT_YES:
                return await self._grant_consent(t)
            if bid == M.BTN_CONSENT_NO:
                return await self._decline_consent(t)
            return await self._send(t, M.consent_reply())
        if bid in nav:
            return await self._nav(t, nav[bid])
        if step in (Step.REVIEW, Step.CROP_REVIEW):
            if bid == M.BTN_SUBMIT:
                return await self._submit(t)
            if bid == M.BTN_EDIT:
                return await self._show_edit_list(t)
            return await self._ask(t)
        if step in identity_flow.IDENTITY_STAGES and (
            bid.startswith(M.IDTYPE_PREFIX) or bid in (M.BTN_NAME_CHANGE, M.BTN_ID_REUPLOAD, M.BTN_SELFIE_NEW)
        ):
            return await self._on_identity_button(t, bid)
        if bid.startswith(M.CHOICE_PREFIX):
            return await self._choice(t, step, bid[len(M.CHOICE_PREFIX):])
        if bid.startswith(M.MONTH_PREFIX) and step in (Step.PLANTING_MONTH, Step.HARVEST_MONTH):
            try:
                month = date.fromisoformat(bid[len(M.MONTH_PREFIX):] + "-01")
            except ValueError:
                return await self._ask(t)
            return await self._month(t, step, month)
        if bid.startswith(M.CROP_PREFIX) and step == Step.CROP_PICK:
            cid = bid[len(M.CROP_PREFIX):]
            if cid in t.crop.crop_candidates and crop_flow.set_crop(t.crop, cid):
                return await self._ask(t)
            return await self._ask(t)
        if bid == M.BTN_VARIETY_UNKNOWN and step == Step.VARIETY:
            crop_flow.set_variety_unknown(t.crop)
            return await self._ask(t)
        await self._ask(t)  # a stale or unknown button: the current question again

    async def _choice(self, t: Turn, step: Step, code: str) -> None:
        try:
            if step in (Step.FARMER_TYPE, Step.LEGAL_STRUCTURE):
                if not farmer_flow.apply_choice(t.draft, step, code):
                    return await self._ask(t)
            elif step == Step.AREA_UNIT:
                crop_flow.apply_area_unit(t.crop, code)
            elif step == Step.QTY_UNIT:
                crop_flow.apply_qty_unit(t.crop, code)
            elif step == Step.KG_PER_BAG:  # the one-tap bag size (Zambia: 50 kg)
                crop_flow.apply_kg_per_bag(t.crop, code)
            else:
                return await self._ask(t)
        except ValidationFailure as e:
            return await self._ask(t, prefix=e.message)
        await self._ask(t)

    async def _month(self, t: Turn, step: Step, month: date) -> None:
        try:
            if step == Step.PLANTING_MONTH:
                if crop_flow.apply_planting(t.crop, month, self._today()):
                    self._set_pending(t, {"type": "confirm_planting", "month": month.isoformat()})
                    return await self._send(t, M.planting_warning_reply(month))
            else:
                crop_flow.apply_harvest(t.crop, month)
        except ValidationFailure as e:
            return await self._ask(t, prefix=e.message)
        await self._ask(t)

    # ------------------------------------------------------------------ text
    async def _flow_text(self, t: Turn, text: str) -> None:
        step = self._step(t)
        low = _norm(text)
        p = self._pending(t) or {}
        kind = p.get("type")

        if t.content.get("id_number_redacted"):  # already removed at ingest; never stored, logged or sent on
            log.info("id number redacted from farmer message", extra={"farmer": mask_phone(t.wa_id)})
            return await self._ask(t, prefix=M.REG_NUMBER_REDACTED if step == Step.REG_NUMBER else M.ID_NUMBER_REFUSED)
        if kind == "cancel":
            if low in YES_WORDS or low in {"yes cancel", "yes, cancel"}:
                self._set_pending(t, None)
                return await self._do_cancel(t)
            if low in NO_WORDS or low in {"no continue", "continue"}:
                self._set_pending(t, None)
                return await self._ask(t, prefix="Okay, let's continue.")
            return await self._repeat_pending(t)
        if kind == "resume":
            if low in {"continue", "yes"} | YES_WORDS:
                self._set_pending(t, None)
                return await self._ask(t)
            if low in {"start over", "restart", "start again"}:
                self._set_pending(t, None)
                return await self._restart(t)
            return await self._repeat_pending(t)
        if kind == "edit_pick":
            if low in {"back to summary", "done", "summary"}:
                return await self._edit_pick(t, None)
            group = self._group_from_text(t, low)
            if group:
                return await self._edit_pick(t, group)
            if low in CANCEL_WORDS | BACK_WORDS:
                self._set_pending(t, None)
                return await self._nav(t, "cancel" if low in CANCEL_WORDS else "back")
            return await self._repeat_pending(t)
        if kind == "confirm_planting":
            self._set_pending(t, None)
            if low in YES_WORDS:
                crop_flow.set_planting(t.crop, date.fromisoformat(p["month"]))
                return await self._ask(t)
            if low in NO_WORDS:
                return await self._ask(t)
            # anything else: read it as a new planting month

        if step == Step.CONSENT:
            if low in YES_WORDS:
                return await self._grant_consent(t)
            if low in NO_WORDS or low in CANCEL_WORDS:
                return await self._decline_consent(t)
            return await self._send(t, M.consent_reply())
        if step in identity_flow.IDENTITY_STAGES and await self._identity_text(t, step, low, text):
            return
        if low in CANCEL_WORDS:
            return await self._nav(t, "cancel")
        if low in FLOW_MENU_WORDS:
            if self._flow(t) in CROP_FLOWS:  # leaving the crop flow loses the answers: confirm first
                return await self._nav(t, "cancel")
            return await self._ask(t, prefix=M.MENU_NOT_YET)
        if low in BACK_WORDS:
            return await self._nav(t, "back")
        if low in SKIP_WORDS:
            return await self._nav(t, "skip")
        if step in (Step.REVIEW, Step.CROP_REVIEW):
            if low in {"submit", "send", "confirm"} | YES_WORDS:
                return await self._submit(t)
            if low in {"edit", "change"}:
                return await self._show_edit_list(t)
            return await self._ask(t, prefix=M.CHOOSE_OPTION)
        try:
            if self._flow(t) in CROP_FLOWS:
                return await self._crop_text(t, step, text, low)
            if step in farmer_flow.TEXT_STEPS | farmer_flow.CHOICE_STEPS:
                farmer_flow.apply_text(t.draft, step, text)
                return await self._ask(t)
        except ValidationFailure as e:
            return await self._ask(t, prefix=e.message)
        if step == Step.ORG_CERTIFICATE:
            return await self._ask(t, prefix="Please send the certificate as a photo or PDF, or tap Skip.")
        if step in identity_flow.IDENTITY_STAGES:
            return await self._ask(t, prefix="Please send a photo, or tap Skip.")
        await self._ask(t, prefix=M.NOT_UNDERSTOOD)

    async def _crop_text(self, t: Turn, step: Step, text: str, low: str) -> None:
        c = t.crop
        if step in (Step.CROP_NAME, Step.CROP_PICK):
            exact = crop_catalog.exact_match(text)
            if exact:
                crop_flow.set_crop(c, exact)
                return await self._ask(t)
            if not crop_flow.apply_crop_text(c, text):
                return await self._ask(t, prefix=M.NO_CROP_MATCH)
            return await self._ask(t)
        if step == Step.FARM_LOCATION:
            return await self._ask(t, prefix="Please share the location with 📎 (Attach) → Location, or tap Skip.")
        if step == Step.AREA_VALUE:
            crop_flow.apply_area_text(c, text)
        elif step == Step.AREA_UNIT:
            crop_flow.apply_area_unit(c, low)
        elif step == Step.VARIETY:
            if low in {"don't know", "dont know", "do not know", "unknown", "not sure", "sijui"}:
                crop_flow.set_variety_unknown(c)
            else:
                crop_flow.apply_variety_text(c, text)
        elif step in (Step.PLANTING_MONTH, Step.HARVEST_MONTH):
            month = validators.parse_month(text, self._today(), prefer_future=step == Step.HARVEST_MONTH)
            if month is None:
                return await self._ask(t, prefix="Sorry, I couldn't read that month. Please choose one from the list, "
                                                 "or type it like *Mar 2026*.")
            return await self._month(t, step, month)
        elif step == Step.QTY_VALUE:
            crop_flow.apply_qty_text(c, text)
        elif step == Step.QTY_UNIT:
            crop_flow.apply_qty_unit(c, low)
        elif step == Step.KG_PER_BAG:
            crop_flow.apply_kg_per_bag(c, text)
        elif step == Step.SALE_QTY:
            crop_flow.apply_sale_text(c, text)
        elif step == Step.CROP_PHOTOS:
            return await self._ask(t, prefix="Please send the photos of the crop.")
        await self._ask(t)

    # ------------------------------------------------------------------ media and location
    async def _flow_media(self, t: Turn) -> None:
        step, mtype = self._step(t), t.msg.type
        if step == Step.COLLECT_ID_DOCUMENT:
            return await self._on_identity_media(t)
        if step == Step.COLLECT_SELFIE:
            if mtype == "document":
                return await self._ask(t, prefix=M.SELFIE_NOT_FILE)
            return await self._on_identity_media(t)
        if step == Step.ORG_CERTIFICATE:
            try:
                row = await self.c.media.ingest(
                    self.session, owner_type=MediaOwner.FARMER, owner_id=t.farmer.id,
                    purpose=MediaPurpose.ORG_CERTIFICATE, media_id=t.content["media_id"],
                    allowed_mime=self.s.certificate_mime,
                )
            except MediaRejected as e:
                return await self._ask(t, prefix=e.user_message)
            t.draft.org_certificate_media, t.draft.org_certificate_skipped = str(row.id), False
            return await self._ask(t, prefix="Certificate received ✅.")
        if step == Step.CROP_PHOTOS:  # a photo, or an image file sent as a Document (the type is read from the bytes)
            try:
                row = await self.c.media.ingest(
                    self.session, owner_type=MediaOwner.FARMER, owner_id=t.farmer.id,
                    purpose=MediaPurpose.CROP_PHOTO, media_id=t.content["media_id"],
                    allowed_mime=self.s.allowed_image_mime,
                )
            except MediaRejected as e:
                return await self._ask(t, prefix=e.user_message)
            if str(row.id) not in t.crop.photo_ids:
                t.crop.photo_ids.append(str(row.id))
            if crop_flow.next_step(t.crop) == Step.CROP_PHOTOS and await self._another_upload_coming(t):
                return  # the next photo is on its way (sent together): it answers, so no "send more photos" now
            return await self._ask(t)
        await self._ask(t, prefix=M.WRONG_TYPE)

    async def _another_upload_coming(self, t: Turn) -> bool:
        """True when another image/document from this farmer is waiting to be processed, or arrives within
        PHOTO_BATCH_WAIT_SECONDS. Photos picked together in WhatsApp come as separate webhook calls a moment apart."""
        deadline = time.monotonic() + max(self.s.photo_batch_wait_seconds, 0)
        while True:
            async with self.c.db.sessionmaker() as s:  # a separate session sees rows the webhook committed meanwhile
                waiting = (await s.execute(
                    select(Message.id).where(
                        Message.wa_id == t.wa_id, Message.direction == "INBOUND", Message.id != t.msg.id,
                        Message.type.in_(("image", "document")), Message.processing_status == "received",
                    ).limit(1)
                )).first()
            if waiting is not None:
                return True
            if time.monotonic() >= deadline:
                return False
            await asyncio.sleep(0.5)

    async def _flow_location(self, t: Turn) -> None:
        step, c = self._step(t), t.content
        if step not in (Step.FARM_LOCATION, Step.ADDRESS):
            return await self._ask(t, prefix=M.WRONG_TYPE)
        try:
            lat, lon = validators.validate_lat_lon(c.get("latitude"), c.get("longitude"))
        except ValidationFailure as e:
            return await self._ask(t, prefix=e.message)
        if step == Step.ADDRESS:  # the farmer's address as a pin (+ the place name/address WhatsApp sends, if any)
            farmer_flow.apply_address_pin(t.draft, lat, lon, c.get("location_name"), c.get("location_address"))
            return await self._ask(t, prefix="Address received ✅.")
        t.crop.latitude, t.crop.longitude, t.crop.location_skipped = lat, lon, False
        t.crop.location_accuracy = c.get("accuracy")
        await self._ask(t, prefix="Location received ✅.")

    # ------------------------------------------------------------------ consent, restart, submit
    async def _grant_consent(self, t: Turn) -> None:
        t.farmer = await farmer_service.create_on_consent(
            self.session, t.wa_id, t.content.get("profile_name"), M.CONSENT_TEXT_VERSION
        )
        t.sess.farmer_id = t.farmer.id
        t.msg.farmer_id = t.farmer.id
        t.draft = Draft()
        await self._ask(t, prefix="Thank you!")

    async def _decline_consent(self, t: Turn) -> None:
        self._clear_flow(t)  # nothing was stored (the farmer record is created only on consent)
        await self._send(t, Reply(M.CONSENT_DECLINED))

    async def _restart(self, t: Turn) -> None:
        """'Start over' after a pause: the answers, uploads and identity images go; consent is kept."""
        f = t.farmer
        if f is not None:
            await self.c.identity.delete_all(self.session, f.id)
            ids = (await self.session.execute(
                select(Media.id).where(Media.owner_type == MediaOwner.FARMER.value, Media.owner_id == f.id)
            )).scalars().all()
            await self.c.media.hard_delete(self.session, list(ids))
        t.draft = Draft()
        await self._ask(t, prefix="Okay, let's start again.")

    async def _submit(self, t: Turn) -> None:
        flow = self._flow(t)
        if flow in FARMER_FLOWS:
            if farmer_flow.next_step(t.draft) != Step.REVIEW:
                return await self._ask(t)
            await farmer_service.submit(self.session, t.farmer, t.draft, self.c.identity, self.c.media)
            self._clear_flow(t)
            return await self._send(t, Reply(M.FARMER_SUBMITTED if flow == Flow.FARMER_REGISTRATION else M.FARMER_RESUBMITTED))
        if not routing.can_register_crops(t.farmer.status if t.farmer else None):
            self._clear_flow(t)
            return await self._send(t, Reply(M.CROPS_BLOCKED))
        if not crop_flow.complete(t.crop):
            return await self._ask(t)
        name = crop_catalog.display_name(t.crop.crop_id)
        if flow == Flow.CROP_REGISTRATION:
            await crop_service.submit_new(self.session, t.farmer, t.crop)
            self._clear_flow(t)
            return await self._send(t, M.menu_reply(M.crop_submitted(name), another=True))
        crop = await crop_service.farmer_crop(self.session, t.farmer.id, t.sess.editing_entity_id)
        if crop is None:
            self._clear_flow(t)
            return await self._my_crops(t, prefix=M.CROP_NOT_FOUND)
        if await crop_service.is_locked(self.session, crop):
            self._clear_flow(t)
            return await self._send(t, M.menu_reply(M.CROP_LOCKED))
        back = await crop_service.save_edit(self.session, crop, t.crop, self.c.media)
        self._clear_flow(t)
        await self._send(t, M.menu_reply(M.crop_edit_saved(name, back)))

    # ================================================================== main menu (approved farmers)
    async def _menu(self, t: Turn, bid: str | None, low: str) -> None:
        if bid:
            return await self._menu_button(t, bid)
        if t.msg.type != "text":
            return await self._send(t, M.menu_reply(M.WRONG_TYPE))
        if low in MENU_WORDS:
            return await self._send(t, M.menu_reply())
        if low in {"register a crop", "register crop", "register", "add crop", "add a crop", "new crop"}:
            return await self._start_crop(t)
        if low in {"my crops", "crops", "view crops"}:
            return await self._my_crops(t)
        if low == "help":
            return await self._send(t, M.menu_reply(M.HELP))
        await self._menu_text_ai(t, t.content.get("text") or "")

    async def _menu_button(self, t: Turn, bid: str) -> None:
        if bid == M.BTN_MENU_REGISTER_CROP:
            return await self._start_crop(t)
        if bid == M.BTN_MENU_MY_CROPS:
            return await self._my_crops(t)
        if bid == M.BTN_MENU_HELP:
            return await self._send(t, M.menu_reply(M.HELP))
        if bid.startswith(M.CROPS_PAGE_PREFIX):
            page = int(bid[len(M.CROPS_PAGE_PREFIX):]) if bid[len(M.CROPS_PAGE_PREFIX):].isdigit() else 0
            return await self._my_crops(t, page=page)
        if bid.startswith(M.CROP_VIEW_PREFIX):
            return await self._crop_detail(t, bid[len(M.CROP_VIEW_PREFIX):])
        if bid.startswith(M.CROP_EDIT_PREFIX):
            return await self._start_crop_edit(t, bid[len(M.CROP_EDIT_PREFIX):])
        if bid.startswith(M.CROP_DELETE_YES_PREFIX):
            return await self._delete_crop(t, bid[len(M.CROP_DELETE_YES_PREFIX):])
        if bid == M.BTN_CROP_DELETE_NO:
            return await self._my_crops(t, prefix="Okay, nothing was deleted.")
        if bid.startswith(M.CROP_DELETE_PREFIX):
            crop = await crop_service.farmer_crop(self.session, t.farmer.id, bid[len(M.CROP_DELETE_PREFIX):])
            if crop is None:
                return await self._my_crops(t, prefix=M.CROP_NOT_FOUND)
            if await crop_service.is_locked(self.session, crop):
                return await self._send(t, M.menu_reply(M.CROP_LOCKED))
            return await self._send(t, M.delete_confirm_reply(crop.id, crop_catalog.display_name(crop.crop_id)))
        await self._send(t, M.menu_reply())  # a stale button (e.g. from a registration step)

    async def _start_crop(self, t: Turn) -> None:
        if not routing.can_register_crops(t.farmer.status if t.farmer else None):
            return await self._send(t, Reply(M.CROPS_BLOCKED))
        t.sess.current_flow, t.sess.editing_entity_id = Flow.CROP_REGISTRATION.value, None
        t.crop = CropDraft()
        await self._ask(t)

    async def _my_crops(self, t: Turn, *, page: int = 0, prefix: str | None = None) -> None:
        crops = await crop_service.farmer_crops(self.session, t.farmer.id)
        if not crops:
            text = M.NO_CROPS if prefix is None else f"{prefix}\n\n{M.NO_CROPS}"
            return await self._send(t, M.menu_reply(text))
        pages = max(1, -(-len(crops) // CROPS_PAGE_SIZE))
        page = min(max(page, 0), pages - 1)
        chunk = crops[page * CROPS_PAGE_SIZE:(page + 1) * CROPS_PAGE_SIZE]
        rows = [
            ListRow(f"{M.CROP_VIEW_PREFIX}{c.id}", crop_catalog.display_name(c.crop_id)[:24],
                    M.crop_row_description(c.area_hectares, c.expected_harvest_month, c.status))
            for c in chunk
        ]
        if page + 1 < pages:
            rows.append(ListRow(f"{M.CROPS_PAGE_PREFIX}{page + 1}", "More crops"))
        rows.append(ListRow(M.BTN_MENU, "Main menu"))
        body = f"Your crops ({len(crops)}). Tap one to see the details, edit or delete it."
        if pages > 1:
            body += f" Page {page + 1} of {pages}."
        if prefix:
            body = f"{prefix}\n\n{body}"
        await self._send(t, Reply(body, list_rows=rows, list_button_label="My crops"))

    async def _crop_detail(self, t: Turn, crop_id: str) -> None:
        crop = await crop_service.farmer_crop(self.session, t.farmer.id, crop_id)
        if crop is None:
            return await self._my_crops(t, prefix=M.CROP_NOT_FOUND)
        editable = not await crop_service.is_locked(self.session, crop)
        body = M.crop_detail_body(crop, editable=editable)
        if editable:
            buttons = [Button(f"{M.CROP_EDIT_PREFIX}{crop.id}", "Edit"),
                       Button(f"{M.CROP_DELETE_PREFIX}{crop.id}", "Delete"),
                       Button(M.BTN_MENU_MY_CROPS, "My crops")]
        else:
            buttons = [Button(M.BTN_MENU_MY_CROPS, "My crops")]
        await self._send(t, Reply(body, buttons=buttons))

    async def _start_crop_edit(self, t: Turn, crop_id: str) -> None:
        if not routing.can_register_crops(t.farmer.status if t.farmer else None):
            return await self._send(t, Reply(M.CROPS_BLOCKED))
        crop = await crop_service.farmer_crop(self.session, t.farmer.id, crop_id)
        if crop is None:
            return await self._my_crops(t, prefix=M.CROP_NOT_FOUND)
        if await crop_service.is_locked(self.session, crop):
            return await self._send(t, M.menu_reply(M.CROP_LOCKED))
        c = await crop_service.draft_from_crop(self.session, crop)
        t.sess.current_flow, t.sess.editing_entity_id = Flow.CROP_EDIT.value, crop.id
        t.crop = c
        requested = [g for g in (crop.review_requested_fields or []) if g in crop_flow.GROUPS]
        if crop.status == "needs_info" and requested:  # only what Ops asked for
            c.allowed_groups = requested
            for g in requested:
                crop_flow.clear_group(c, g)
            return await self._ask(t)
        await self._show_edit_list(t)

    async def _delete_crop(self, t: Turn, crop_id: str) -> None:
        crop = await crop_service.farmer_crop(self.session, t.farmer.id, crop_id)
        if crop is None:
            return await self._my_crops(t, prefix=M.CROP_NOT_FOUND)
        if await crop_service.is_locked(self.session, crop):
            return await self._send(t, M.menu_reply(M.CROP_LOCKED))
        await crop_service.soft_delete(self.session, crop, self.c.media)
        await self._send(t, M.menu_reply(M.crop_deleted(crop_catalog.display_name(crop.crop_id))))

    async def _menu_text_ai(self, t: Turn, text: str) -> None:
        """Free text at the main menu: Claude says what the farmer wants; Python decides what happens."""
        n = len(await crop_service.farmer_crops(self.session, t.farmer.id))
        first = (t.farmer.full_name or "").split(" ")[0] or None
        ctx = ClaudeContext(facts={"first_name": first, "crops_registered": n}, history=await self._history(t),
                            message_text=text, now=utcnow())
        ai = await self.c.claude.interpret(ctx)
        if ai is None:
            return await self._send(t, M.menu_reply(M.FALLBACK_AI_DOWN))
        log.info("menu intent", extra={"intent": ai.intent.value})
        if ai.intent == Intent.OPT_OUT:
            return await self._opt_out(t)
        if ai.intent == Intent.REQUEST_HUMAN_SUPPORT:
            return await self._handoff(t, "farmer asked for human support")
        if ai.intent == Intent.REGISTER_CROP:
            return await self._start_crop(t)
        if ai.intent in (Intent.VIEW_CROPS, Intent.CHECK_STATUS):
            return await self._my_crops(t, prefix="Your farmer registration is approved ✅." if ai.intent == Intent.CHECK_STATUS else None)
        ok, why = reply_guard.check_reply(ai.suggested_response, t.farmer.full_name)
        if not ok:
            log.warning("claude reply rejected by guard", extra={"reason": why})
        await self._send(t, M.menu_reply(ai.suggested_response if ok else None))

    async def _history(self, t: Turn) -> list[tuple[str, str]]:
        rows = (
            await self.session.execute(
                select(Message)
                .where(Message.wa_id == t.wa_id, Message.id != t.msg.id, Message.status != "failed")
                .order_by(Message.created_at.desc())
                .limit(self.s.history_limit)
            )
        ).scalars().all()
        out = []
        for r in reversed(rows):
            body = (r.content or {}).get("text")
            if r.type == "location":
                body = "[shared a location]"
            elif r.type == "image":
                body = "[sent a photo]"
            if body:
                out.append(("farmer" if r.direction == "INBOUND" else "ezina", body))
        return out

    # ================================================================== opt-out / handoff
    async def _opt_out(self, t: Turn) -> None:
        if t.farmer is not None:
            t.farmer.opted_out, t.farmer.opted_out_at = True, utcnow()
        log.info("farmer opted out", extra={"farmer": mask_phone(t.wa_id)})
        await self._send(t, Reply(M.OPTED_OUT))

    async def _handoff(self, t: Turn, reason: str) -> None:
        t.sess.handoff, t.sess.handoff_reason, t.sess.handoff_at = True, reason, utcnow()
        t.sess.resume_step = t.sess.current_step
        await self._send(t, Reply(M.HANDOFF))
        await self.c.ops.handoff(t.wa_id, reason)

    # ================================================================== identity (ID document + selfie)
    # Reused from the earlier registration flow; only the way the next question is sent changed (`_ask`).
    async def _on_identity_media(self, t: Turn) -> None:
        d, c = t.draft, t.content
        step = self._step(t)
        if step == Step.COLLECT_SELFIE and d.face_choice_pending:  # waiting for [Take a new selfie] / [Upload another ID]
            return await self._ask(t)
        challenge = challenge_at = None
        if step == Step.COLLECT_ID_DOCUMENT:
            if d.name_choice_pending:  # waiting for [Change my name] / [Upload another ID]: show the choice again
                return await self._ask(t)
            if not d.id_type:
                return await self._ask(t, prefix=M.id_text("id.choose_first"))
            kind, attempt = (IdentityKind.ID_BACK if d.id_front_doc else IdentityKind.ID_FRONT), d.id_attempts + 1
        else:
            kind, attempt = IdentityKind.SELFIE, d.selfie_attempts + 1
            arrived = aware(t.msg.wa_timestamp) or utcnow()
            if identity_flow.challenge_expired(d, arrived, self.s.selfie_challenge_ttl_minutes):
                identity_flow.issue_challenge(d, utcnow())  # too late: the new challenge replaces the old one
                return await self._ask(t, prefix=M.SELFIE_NEW_CHALLENGE)
            challenge, challenge_at = d.selfie_challenge, d.selfie_challenge_at
        selfie = kind == IdentityKind.SELFIE
        try:
            doc = await self.c.identity.ingest(
                self.session, farmer_id=t.farmer.id, country=d.id_country, kind=kind,
                id_document_type=d.id_type if kind != IdentityKind.SELFIE else None, media_id=c["media_id"],
                attempt=attempt, challenge=challenge, challenge_issued_at=challenge_at,
                # too small to read: refused once with a tip, the second one is accepted (the step is optional)
                allow_low_res=(d.selfie_too_small if selfie else d.id_too_small) >= 1, message_type=t.msg.type,
            )
        except IdentityRejected as e:
            if e.reason == "low_resolution":
                if selfie:
                    d.selfie_too_small += 1
                else:
                    d.id_too_small += 1
            return await self._identity_failed(t, kind, e)
        if selfie:
            d.selfie_too_small = 0
        else:
            d.id_too_small = 0
        if kind == IdentityKind.SELFIE:
            return await self._face_check_selfie(t, doc)
        if kind == IdentityKind.ID_FRONT:
            return await self._name_check_front(t, doc)
        d.id_back_doc = str(doc.id)
        d.id_attempts = 0
        await self._ask(t, "Got it ✅.")

    async def _identity_failed(self, t: Turn, kind: IdentityKind, e: IdentityRejected) -> None:
        """One main thing to fix; after IDENTITY_MAX_ATTEMPTS the item becomes NEEDS_HELP and the flow moves on."""
        d, selfie = t.draft, kind == IdentityKind.SELFIE
        if e.counts_as_attempt:
            n = (d.selfie_attempts if selfie else d.id_attempts) + 1
            if selfie:
                d.selfie_attempts = n
            else:
                d.id_attempts = n
            if n >= self.s.identity_max_attempts:
                if selfie:
                    d.selfie_needs_help, d.selfie_attempts = True, 0
                else:
                    d.id_needs_help, d.id_attempts = True, 0
                log.warning("identity needs help", extra={
                    "farmer": mask_phone(t.wa_id), "item": "selfie" if selfie else "id_document", "reason": e.reason})
                return await self._ask(t, f"{e.user_message}\n\n{M.ID_NEEDS_HELP}")
            if selfie:
                identity_flow.issue_challenge(d, utcnow())  # a new challenge on every retry
        await self._ask(t, prefix=e.user_message)

    async def _identity_text(self, t: Turn, step: Step, low: str, text: str) -> bool:
        """Text answers at the ID / selfie steps while a name or face choice is open. True when handled."""
        d = t.draft
        if step == Step.COLLECT_ID_DOCUMENT and d.name_choice_pending:
            if d.name_awaiting:
                await self._name_new(t, text)
                return True
            if low in {"change my name", "change name", "change my name please"}:
                await self._name_ask(t)
                return True
            if low in {"upload another id", "upload another", "another id", "different id", "new id", "send another id"}:
                await self._name_reupload(t)
                return True
            if low in SKIP_WORDS | CANCEL_WORDS | BACK_WORDS:
                return False
            await self._ask(t)  # show the two buttons again
            return True
        if step == Step.COLLECT_SELFIE and d.face_choice_pending:
            if low in {"take a new selfie", "new selfie", "another selfie", "retake", "retake selfie", "send another selfie"}:
                await self._face_new_selfie(t)
                return True
            if low in {"upload another id", "upload another", "another id", "different id", "new id", "send another id"}:
                await self._face_other_id(t)
                return True
            if low in SKIP_WORDS | CANCEL_WORDS | BACK_WORDS:
                return False
            await self._ask(t)
            return True
        if step == Step.COLLECT_ID_DOCUMENT and not d.id_front_doc and not d.name_choice_pending:
            it = identity_flow.match_type_text(d.id_country, text)  # "passport", "omang": that ID instead
            if it and it.code != d.id_type:
                identity_flow.select_type(d, it)
                await self._ask(t)
                return True
        return False

    async def _on_identity_button(self, t: Turn, bid: str) -> None:
        d = t.draft
        step = self._step(t)
        if step == Step.COLLECT_ID_DOCUMENT and d.name_choice_pending and bid not in (M.BTN_NAME_CHANGE, M.BTN_ID_REUPLOAD):
            return await self._ask(t)  # the choice is open: every other ID button just shows it again
        if step == Step.COLLECT_SELFIE and d.face_choice_pending:  # the face-check choice
            if bid == M.BTN_SELFIE_NEW:
                return await self._face_new_selfie(t)
            if bid == M.BTN_ID_REUPLOAD:
                return await self._face_other_id(t)
            return await self._ask(t)
        if step != Step.COLLECT_ID_DOCUMENT:  # stale button from an earlier message
            return await self._ask(t)
        if bid in (M.BTN_NAME_CHANGE, M.BTN_ID_REUPLOAD):  # the name-check choice
            if not d.name_choice_pending:
                return await self._ask(t)
            return await (self._name_ask(t) if bid == M.BTN_NAME_CHANGE else self._name_reupload(t))
        if bid == M.IDTYPE_NONE:  # "I don't have any of these": operations follow up
            d.id_needs_help = True
            log.warning("identity needs help", extra={"farmer": mask_phone(t.wa_id), "item": "id_document", "reason": "no_id"})
            return await self._ask(t, M.ID_NEEDS_HELP)
        if bid.startswith(M.IDTYPE_PREFIX):
            it = identity_flow.find_type(d.id_country, bid[len(M.IDTYPE_PREFIX):])
            if it:
                identity_flow.select_type(d, it)
        await self._ask(t)

    # ---------------------------------------------------------------------- ID name check (advisory)
    async def _name_check_front(self, t: Turn, doc: IdentityDocument) -> None:
        """After an ID front was accepted and stored: read the name on it and compare. Never verifies anyone."""
        status = await self._extract_name_with_hold(t, doc)
        if status == NameCheckStatus.ERROR:  # no name read, or the check failed: flagged for Ops, never blocks
            return await self._id_accepted(t, doc, M.NAME_NOT_READ)
        if status != NameCheckStatus.PENDING:  # SKIPPED (off / not configured): say nothing
            return await self._id_accepted(t, doc, "Got it ✅.")
        await self._name_compare(t, doc)

    async def _extract_name_with_hold(self, t: Turn, doc: IdentityDocument) -> NameCheckStatus:
        if self.c.doc_extract.available:
            await self._send_now(t, Reply(M.NAME_CHECK_HOLD))
        return await self.c.identity.extract_name(doc, self.c.doc_extract)

    async def _name_compare(self, t: Turn, doc: IdentityDocument) -> None:
        """Compare the farmer's name with this turn's OCR result (no API call) and route on the result."""
        d = t.draft
        status = self.c.identity.compare_name(doc, d.full_name or (t.farmer.full_name if t.farmer else None))
        if status == NameCheckStatus.MATCHED:
            doc.name_check_attempts = d.name_check_attempts
            d.name_choice_pending = d.name_awaiting = False
            d.name_check_doc = None
            return await self._id_accepted(t, doc, M.ID_RECEIVED)
        if status == NameCheckStatus.ERROR:  # nothing could be compared: flagged for Ops, never blocks
            d.name_choice_pending = d.name_awaiting = False
            d.name_check_doc = None
            return await self._id_accepted(t, doc, M.NAME_NOT_READ)
        d.name_check_attempts += 1  # PARTIAL / MISMATCH
        doc.name_check_attempts = d.name_check_attempts
        d.name_awaiting = False
        if d.name_check_attempts >= self.s.name_check_max_attempts:
            d.name_choice_pending, d.name_check_doc, d.id_front_doc = False, None, None
            d.id_needs_help = True  # the document stays stored with its result for the operations team
            log.warning("identity needs help", extra={"farmer": mask_phone(t.wa_id), "item": "id_document",
                                                       "reason": "name_check", "result": status.value})
            return await self._ask(t, M.NAME_CHECK_GIVE_UP)
        d.name_choice_pending, d.name_check_doc = True, str(doc.id)
        t.sess.current_step = Step.COLLECT_ID_DOCUMENT.value
        await self._send(t, M.name_mismatch_reply(d.full_name))

    async def _name_ask(self, t: Turn) -> None:
        t.draft.name_awaiting = True
        await self._send(t, Reply(M.NAME_ASK))

    async def _name_reupload(self, t: Turn) -> None:
        """[Upload another ID]: the compared document goes, then a new photo."""
        await self.c.identity.supersede(self.session, t.farmer.id, IdentityKind.ID_FRONT)
        identity_flow.reset_id(t.draft)  # also clears the pending choice; the attempt count is kept
        await self._ask(t)

    async def _name_new(self, t: Turn, raw: str) -> None:
        """The farmer typed their name as written on the ID: update it and re-compare (no API call)."""
        d = t.draft
        try:
            name = validators.validate_name(raw)
        except ValidationFailure:
            d.name_awaiting = True
            return await self._send(t, Reply(M.NAME_INVALID))
        d.full_name, d.name_awaiting = name, False
        doc = await self.session.get(IdentityDocument, uuid.UUID(d.name_check_doc)) if d.name_check_doc else None
        if doc is not None and getattr(doc, "ocr", None) is None:  # a later turn: read the stored ID again
            await self.c.identity.extract_name(doc, self.c.doc_extract)
        if doc is None or getattr(doc, "ocr", None) is None or doc.name_check_status != NameCheckStatus.PENDING.value:
            # nothing to compare against (the check is off or failed): carry on, operations review it
            d.name_choice_pending, d.name_check_doc = False, None
            return await self._ask(t)
        await self._name_compare(t, doc)

    # ---------------------------------------------------------------------- selfie face check (advisory)
    async def _doc(self, ref: str | None) -> IdentityDocument | None:
        if not ref:
            return None
        doc = await self.session.get(IdentityDocument, uuid.UUID(ref))
        return doc if doc is not None and doc.status == IdentityDocStatus.ACCEPTED.value else None

    async def _id_accepted(self, t: Turn, doc: IdentityDocument, prefix: str) -> None:
        """An ID front was accepted. If a selfie is already on file, compare it with this ID now."""
        d = t.draft
        d.id_front_doc, d.id_attempts = str(doc.id), 0
        selfie = await self._doc(d.selfie_doc)
        if selfie is not None and self.c.face_verify.available:
            return await self._face_check(t, selfie, doc, prefix)
        await self._ask(t, prefix)

    async def _face_check_selfie(self, t: Turn, selfie: IdentityDocument) -> None:
        id_doc = await self._doc(t.draft.id_front_doc)
        await self._face_check(t, selfie, id_doc, M.SELFIE_RECEIVED)

    async def _face_check(self, t: Turn, selfie: IdentityDocument, id_doc: IdentityDocument | None, prefix: str) -> None:
        d = t.draft
        if self.c.face_verify.available and id_doc is not None:  # the check is slow: say so first
            await self._send_now(t, Reply(M.FACE_CHECK_HOLD))
        status = await self.c.identity.face_check(selfie, id_doc, self.c.face_verify)
        if status in (FaceCheckStatus.MATCHED, FaceCheckStatus.SKIPPED, FaceCheckStatus.ERROR, FaceCheckStatus.PENDING_ID):
            selfie.face_check_attempts = d.face_check_attempts
            d.selfie_doc, d.selfie_attempts = str(selfie.id), 0
            d.face_check_doc, d.face_choice_pending = None, False
            if status == FaceCheckStatus.ERROR:  # the check could not run: say it is pending (operations are flagged)
                prefix = f"{prefix}\n\n{M.FACE_CHECK_PENDING}" if prefix else M.FACE_CHECK_PENDING
            return await self._ask(t, prefix)
        d.face_check_attempts += 1  # MISMATCH / NO_FACE_ID / NO_FACE_SELFIE / LIVENESS_FAILED
        selfie.face_check_attempts = d.face_check_attempts
        if d.face_check_attempts >= self.s.face_verify_max_attempts:
            d.selfie_doc, d.face_check_doc, d.face_choice_pending = None, None, False
            d.selfie_needs_help = True  # the photos stay stored with the result for the operations team
            log.warning("identity needs help", extra={"farmer": mask_phone(t.wa_id), "item": "selfie",
                                                       "reason": "face_check", "result": status.value})
            return await self._ask(t, M.FACE_CHECK_GIVE_UP)
        if status == FaceCheckStatus.MISMATCH:
            d.selfie_doc, d.face_check_doc, d.face_choice_pending = None, str(selfie.id), True
            t.sess.current_step = Step.COLLECT_SELFIE.value
            return await self._send(t, M.face_mismatch_reply(M.face_tip(selfie.face_warnings)))
        if status == FaceCheckStatus.NO_FACE_ID:  # the ID photo has no clear face: the selfie is fine, the ID is not
            d.selfie_doc, d.face_check_doc = str(selfie.id), None
            await self.c.identity.supersede(self.session, t.farmer.id, IdentityKind.ID_FRONT)
            d.id_front_doc, d.id_attempts, d.id_deferred = None, 0, False
            return await self._ask(t, prefix=M.FACE_ID_UNCLEAR)
        selfie.status = IdentityDocStatus.REJECTED.value  # NO_FACE_SELFIE / LIVENESS_FAILED: a new selfie, new challenge
        await self.c.identity.release_hash(self.session, selfie)
        d.selfie_doc, d.face_check_doc = None, None
        identity_flow.issue_challenge(d, utcnow())
        tip = M.face_tip(selfie.face_warnings)
        await self._ask(t, prefix=f"{M.FACE_NEW_SELFIE} {tip}" if tip else M.FACE_NEW_SELFIE)

    async def _face_new_selfie(self, t: Turn) -> None:
        d = t.draft
        d.face_choice_pending, d.face_check_doc, d.selfie_doc = False, None, None
        await self.c.identity.supersede(self.session, t.farmer.id, IdentityKind.SELFIE)
        identity_flow.issue_challenge(d, utcnow())
        await self._ask(t, prefix=M.SELFIE_TIPS)

    async def _face_other_id(self, t: Turn) -> None:
        """[Upload another ID]: the old ID goes; the new one is name-checked, then compared with the current selfie."""
        d = t.draft
        d.selfie_doc, d.face_check_doc, d.face_choice_pending = d.face_check_doc, None, False
        await self.c.identity.supersede(self.session, t.farmer.id, IdentityKind.ID_FRONT)
        identity_flow.reset_id(d)
        await self._ask(t)


# ---------------------------------------------------------------------- admin helpers
async def release_handoff(session: AsyncSession, farmer_id: uuid.UUID) -> bool:
    sess = (
        await session.execute(select(ConversationSession).where(ConversationSession.farmer_id == farmer_id))
    ).scalar_one_or_none()
    if sess is None or not sess.handoff:
        return False
    sess.handoff, sess.handoff_reason = False, None
    sess.resume_step = None
    return True

