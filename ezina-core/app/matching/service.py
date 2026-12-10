"""Every state change of a match after the engine created it: Ops review (approve / reject / note / connect, bulk
approve, auto-approve), farmer and buyer responses, queueing the farmer's WhatsApp message (daily limit) and the
buyer's daily email digest. Each change writes a `match_events` row; Ops and buyer changes check `expected_version`
(409 `conflict`). Eligibility is checked again before anything is sent or shown as connected.
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.exc import StaleDataError

from app.buying.models import NotificationEvent
from app.database import utcnow
from app.matching import eligibility as el
from app.matching.config import Config
from app.matching.engine import add_event, cancel_pending_notifications, close
from app.matching.models import Match, MatchStatus
from app.matching.views import connected_contacts, digest_item, farmer_payload
from app.models import User
from ezina_domain.models import Farmer, FarmerMatchNotification

log = logging.getLogger("ezina.core.matching")
S = MatchStatus
CONFLICT_MESSAGE = "This record was just updated by someone else. Reload to see the latest."
RESPONDABLE = {S.NOTIFIED, S.FARMER_INTERESTED, S.BUYER_INTERESTED}


class MatchError(ValueError):
    def __init__(self, message: str, status_code: int = 409, code: str = "invalid_status", field: str | None = None):
        super().__init__(message)
        self.status_code, self.code, self.field = status_code, code, field


async def _flush(session: AsyncSession) -> None:
    try:
        await session.flush()
    except StaleDataError:
        raise MatchError(CONFLICT_MESSAGE, 409, "conflict") from None


async def load(session: AsyncSession, match_id: uuid.UUID, expected_version: int | None = None) -> Match:
    m = (await session.execute(select(Match).where(Match.id == match_id).with_for_update())).scalar_one_or_none()
    if m is None:
        raise MatchError("Match not found.", 404, "not_found")
    if expected_version is not None and m.version != expected_version:
        raise MatchError(CONFLICT_MESSAGE, 409, "conflict")
    return m


async def _require_eligible(session: AsyncSession, m: Match) -> None:
    reason, expired = await el.pair_ineligible_reason(session, m.crop_registration_id, m.buying_request_id)
    if reason:
        if S(m.status) in {S.SUGGESTED, S.OPS_APPROVED, S.NOTIFIED, S.FARMER_INTERESTED, S.BUYER_INTERESTED,
                           S.BOTH_INTERESTED}:
            await close(session, m, reason, expired)
            await session.flush()
        raise MatchError(f"This match is no longer valid: {reason}", 409, "not_eligible")


# ------------------------------------------------------------------ Ops
async def approve(session: AsyncSession, m: Match, actor_id: uuid.UUID | None, actor: str = "ops",
                  note: str | None = None) -> None:
    if m.status != S.SUGGESTED.value:
        raise MatchError(f"Only suggested matches can be approved (this one is {m.status.replace('_', ' ')}).")
    await _require_eligible(session, m)
    before = m.status
    m.status, m.status_reason = S.OPS_APPROVED.value, None
    m.ops_reviewed_by, m.ops_reviewed_at = actor_id, utcnow()
    if note:
        m.ops_note = note
    add_event(session, m, "approve" if actor == "ops" else "auto_approve", before, actor,
              str(actor_id) if actor_id else None, note)


async def review(session: AsyncSession, match_id: uuid.UUID, action: str, note: str | None,
                 expected_version: int | None, actor: User) -> Match:
    note = (note or "").strip() or None
    m = await load(session, match_id, expected_version)
    before = m.status
    if action == "approve":
        await approve(session, m, actor.id, note=note)
    elif action == "reject":
        if not note:
            raise MatchError("Please give the reason.", 422, "note_required", "note")
        if m.status not in (S.SUGGESTED.value, S.OPS_APPROVED.value):
            raise MatchError(f"A {m.status.replace('_', ' ')} match can't be rejected.")
        m.status, m.status_reason, m.ops_note = S.OPS_REJECTED.value, note, note
        m.ops_reviewed_by, m.ops_reviewed_at = actor.id, utcnow()
        await cancel_pending_notifications(session, m.id, "ops_rejected")
        add_event(session, m, "reject", before, "ops", str(actor.id), note)
    elif action == "note":
        if not note:
            raise MatchError("Please write the note.", 422, "note_required", "note")
        m.ops_note = note
        m.updated_at = utcnow()
        add_event(session, m, "note", before, "ops", str(actor.id), note)
    elif action == "connect":
        await connect(session, m, actor, note)
    else:
        raise MatchError(f"Unknown action {action}.", 422, "invalid", "action")
    await _flush(session)
    return m


async def bulk_approve(session: AsyncSession, items: list[tuple[uuid.UUID, int]], actor: User) -> list[dict]:
    out = []
    for match_id, version in items:
        try:
            m = await load(session, match_id, version)
            await _require_eligible(session, m)  # closes it (kept) when the pair is no longer eligible
            async with session.begin_nested():
                await approve(session, m, actor.id)
                await _flush(session)
            out.append({"id": str(match_id), "ok": True, "status": m.status, "version": m.version})
        except MatchError as e:
            out.append({"id": str(match_id), "ok": False, "code": e.code, "message": str(e)})
    return out


async def connect(session: AsyncSession, m: Match, actor: User, note: str | None) -> None:
    """Both sides said yes: share the contacts (farmer: WhatsApp; buyer: email)."""
    if m.status != S.BOTH_INTERESTED.value:
        raise MatchError("Only matches where both sides are interested can be connected.")
    await _require_eligible(session, m)
    before = m.status
    m.status, m.connected_at = S.CONNECTED.value, utcnow()
    if note:
        m.ops_note = note
    add_event(session, m, "connect", before, "ops", str(actor.id), note)
    contacts = await connected_contacts(session, m)
    session.add(FarmerMatchNotification(farmer_id=m.farmer_id, match_id=m.id,
                                        crop_registration_id=m.crop_registration_id, kind="match_connected",
                                        payload=contacts["for_farmer"], status="pending", attempts=0,
                                        next_attempt_at=utcnow()))
    session.add(NotificationEvent(event_type="match.connected", entity_type="match", entity_id=m.id,
                                  recipient_user_id=m.buyer_id, dedupe_key=f"match_connected:{m.id}",
                                  payload=contacts["for_buyer"]))


async def auto_approve(session: AsyncSession, cfg: Config, limit: int = 200) -> int:
    if not cfg.auto_approve_enabled:
        return 0
    rows = (await session.execute(
        select(Match).where(Match.status == S.SUGGESTED.value, Match.score >= cfg.auto_approve_min_score)
        .order_by(Match.score.desc()).limit(limit).with_for_update(skip_locked=True))).scalars().all()
    n = 0
    for m in rows:
        if m.flags:
            continue
        try:
            async with session.begin_nested():
                await approve(session, m, None, actor="system", note=f"Auto-approved (score {m.score})")
                await session.flush()
            n += 1
        except MatchError:
            pass
    return n


# ------------------------------------------------------------------ responses
def _respond(session: AsyncSession, m: Match, side: str, response: str, actor_id: str) -> None:
    if response not in ("interested", "not_interested"):
        raise MatchError("Unknown response.", 422, "invalid", "response")
    current = m.farmer_response if side == "farmer" else m.buyer_response
    if current == response and (m.status in (S.DECLINED.value, S.BOTH_INTERESTED.value)
                                or S(m.status) in RESPONDABLE):
        return  # the same answer again (e.g. a double tap): nothing changes
    if S(m.status) not in RESPONDABLE:
        raise MatchError(f"This match is {m.status.replace('_', ' ')}; it can't be answered now.", 409,
                         "invalid_status")
    before = m.status
    now = utcnow()
    if side == "farmer":
        m.farmer_response, m.farmer_responded_at = response, now
    else:
        m.buyer_response, m.buyer_responded_at = response, now
    if response == "not_interested":
        m.status, m.declined_by, m.status_reason = S.DECLINED.value, side, f"The {side} is not interested."
    elif m.farmer_response == "interested" and m.buyer_response == "interested":
        m.status = S.BOTH_INTERESTED.value
    else:
        m.status = (S.FARMER_INTERESTED if side == "farmer" else S.BUYER_INTERESTED).value
    add_event(session, m, f"{side}_{response}", before, side, actor_id)


async def buyer_respond(session: AsyncSession, user: User, match_id: uuid.UUID, response: str,
                        expected_version: int | None) -> Match:
    m = await load(session, match_id, expected_version)
    if m.buyer_id != user.id or S(m.status) not in {S.NOTIFIED, S.FARMER_INTERESTED, S.BUYER_INTERESTED,
                                                     S.BOTH_INTERESTED, S.CONNECTED, S.DECLINED}:
        raise MatchError("Match not found.", 404, "not_found")
    if response == "interested" and m.buyer_response != response:
        await _require_eligible(session, m)
    _respond(session, m, "buyer", response, str(user.id))
    await _flush(session)
    return m


async def farmer_respond(session: AsyncSession, match_id: uuid.UUID, wa_id: str, response: str) -> Match:
    """From ezina-connect (the farmer tapped a button). The phone must be the match's farmer's."""
    m = await load(session, match_id)
    farmer = await session.get(Farmer, m.farmer_id)
    if farmer is None or farmer.wa_id != wa_id:
        raise MatchError("Match not found.", 404, "not_found")
    if response == "interested" and m.farmer_response != response:
        await _require_eligible(session, m)
    _respond(session, m, "farmer", response, str(farmer.id))
    await _flush(session)
    return m


# ------------------------------------------------------------------ notifications
async def queue_farmer_notifications(session: AsyncSession, cfg: Config, now: datetime | None = None,
                                     limit: int = 500) -> dict:
    """ops_approved matches → one WhatsApp message each, at most `farmer_daily_limit` per farmer per 24 hours,
    best score first. Eligibility is checked again here; the rest wait for the next run."""
    now = now or utcnow()
    rows = (await session.execute(
        select(Match).where(Match.status == S.OPS_APPROVED.value).order_by(Match.score.desc(), Match.created_at)
        .limit(limit).with_for_update(skip_locked=True))).scalars().all()
    sent_today: dict = {}
    counts = {"queued": 0, "waiting": 0, "invalidated": 0}
    for m in rows:
        if m.farmer_id not in sent_today:
            sent_today[m.farmer_id] = (await session.execute(
                select(func.count()).select_from(FarmerMatchNotification).where(
                    FarmerMatchNotification.farmer_id == m.farmer_id,
                    FarmerMatchNotification.kind == "match_found",
                    FarmerMatchNotification.status.notin_(["cancelled"]),
                    FarmerMatchNotification.created_at > now - timedelta(hours=24)))).scalar_one()
        if sent_today[m.farmer_id] >= cfg.farmer_daily_limit:
            counts["waiting"] += 1
            continue
        reason, expired = await el.pair_ineligible_reason(session, m.crop_registration_id, m.buying_request_id, now)
        if reason:
            await close(session, m, reason, expired)
            counts["invalidated"] += 1
            continue
        payload = await farmer_payload(session, m)
        session.add(FarmerMatchNotification(farmer_id=m.farmer_id, match_id=m.id,
                                            crop_registration_id=m.crop_registration_id, kind="match_found",
                                            payload=payload, status="pending", attempts=0, next_attempt_at=now))
        before = m.status
        m.status, m.notified_farmer_at, m.notified_buyer_at = S.NOTIFIED.value, now, now
        add_event(session, m, "notified", before)
        sent_today[m.farmer_id] += 1
        counts["queued"] += 1
    await session.flush()
    return counts


async def buyer_digests(session: AsyncSession, now: datetime | None = None) -> int:
    """One email per buyer with the matches shown to them since the last digest (at most daily, run nightly)."""
    now = now or utcnow()
    rows = (await session.execute(
        select(Match).where(Match.notified_buyer_at.is_not(None), Match.buyer_digest_at.is_(None),
                            Match.status.in_([S.NOTIFIED.value, S.FARMER_INTERESTED.value, S.BUYER_INTERESTED.value,
                                              S.BOTH_INTERESTED.value]))
        .order_by(Match.buyer_id, Match.score.desc()))).scalars().all()
    by_buyer: dict = {}
    for m in rows:
        by_buyer.setdefault(m.buyer_id, []).append(m)
    day = now.date().isoformat()
    n = 0
    for buyer_id, matches in by_buyer.items():
        key = f"match_digest:{buyer_id}:{day}"
        if (await session.execute(select(NotificationEvent.id).where(NotificationEvent.dedupe_key == key))).first():
            continue
        items = [await digest_item(session, m) for m in matches]
        session.add(NotificationEvent(event_type="match.digest", entity_type="buyer", entity_id=buyer_id,
                                      recipient_user_id=buyer_id, dedupe_key=key,
                                      payload={"count": len(items), "items": items[:20]}))
        # without changing the version (the buyer's open page stays valid)
        await session.execute(update(Match).where(Match.id.in_([m.id for m in matches])).values(buyer_digest_at=now)
                              .execution_options(synchronize_session=False))
        n += 1
    return n
