"""Buying-request operations on the database: create, edit, submit, pause, resume, cancel, renew, Ops review, expiry.

Every change, in one transaction: the row (optimistic locking on `version`: a stale `expected_version`, or a
concurrent update, is a 409 `conflict`), a `buying_request_history` snapshot, the `review_actions` row for Ops
decisions, and a `notification_events` row when the buyer must be told. Only verified buyers may change requests.
"""
from __future__ import annotations

import logging
import uuid
from dataclasses import fields as dc_fields
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select, update
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.exc import StaleDataError

from app.buying import rules
from app.buying.models import (
    BuyingRequest,
    BuyingRequestHistory,
    BuyingRequestLocation,
    Country,
    Grade,
    NotificationEvent,
)
from app.buying.models import RequestStatus as S
from app.database import aware, utcnow
from app.matching.engine import area_index, invalidate_for, trigger
from app.models import Buyer, BuyerStatus, User
from ezina_domain.enums import ReviewAction, ReviewEntity
from ezina_domain.models import Crop, CropVariety, ReviewActionLog

log = logging.getLogger("ezina.core.buying")

CONFLICT_MESSAGE = "This record was just updated by someone else. Reload to see the latest."
ENTITY = "buying_request"
REVIEW_RESULT = {ReviewAction.APPROVE: S.ACTIVE, ReviewAction.REJECT: S.REJECTED, ReviewAction.REQUEST_INFO: S.NEEDS_INFO}
REVIEW_EVENT = {ReviewAction.APPROVE: "buying_request.approved", ReviewAction.REJECT: "buying_request.rejected",
                ReviewAction.REQUEST_INFO: "buying_request.needs_info"}
FIELD_NAMES = [f.name for f in dc_fields(rules.Fields) if f.name != "locations"]


class BuyingError(ValueError):
    """For the API: status_code, code (conflict / invalid_status / not_verified / ...) and the field, if any."""

    def __init__(self, message: str, status_code: int = 409, code: str = "invalid_status", field: str | None = None):
        super().__init__(message)
        self.status_code, self.code, self.field = status_code, code, field


def conflict() -> BuyingError:
    return BuyingError(CONFLICT_MESSAGE, 409, "conflict")


# ------------------------------------------------------------------ loading and checks
async def buyer_of(session: AsyncSession, user: User) -> Buyer:
    b = await session.get(Buyer, user.id)
    if b is None:
        raise BuyingError("Finish your buyer profile first.", 403, "not_verified")
    return b


def require_verified(b: Buyer, user: User) -> None:
    if b.status != BuyerStatus.VERIFIED.value or not user.is_active:
        raise BuyingError("Only verified buyers can create or change buying requests.", 403, "not_verified")


async def country_of(session: AsyncSession, code: str | None) -> Country:
    c = await session.get(Country, code) if code else None
    if c is None or not c.active:
        raise BuyingError("Buying requests are not open for buyers in your country yet. Please contact Ezina.", 422,
                          "country_not_supported")
    return c


async def own_request(session: AsyncSession, user: User, request_id: uuid.UUID, lock: bool = False) -> BuyingRequest:
    stmt = select(BuyingRequest).where(BuyingRequest.id == request_id, BuyingRequest.buyer_id == user.id)
    if lock:
        stmt = stmt.with_for_update()
    r = (await session.execute(stmt)).scalar_one_or_none()
    if r is None:  # another buyer's request is "not found", never "forbidden"
        raise BuyingError("Buying request not found.", 404, "not_found")
    return r


def check_version(r: BuyingRequest, expected: int | None) -> None:
    if expected is not None and expected != r.version:
        raise conflict()


async def flush(session: AsyncSession) -> None:
    try:
        await session.flush()
    except StaleDataError:  # someone else updated the row between our read and our write
        raise conflict() from None


async def locations(session: AsyncSession, request_id: uuid.UUID) -> list[str]:
    rows = (await session.execute(
        select(BuyingRequestLocation.location_text).where(BuyingRequestLocation.buying_request_id == request_id)
        .order_by(BuyingRequestLocation.sort_order)
    )).scalars().all()
    return list(rows)


def fields_of(r: BuyingRequest, locs: list[str]) -> rules.Fields:
    return rules.Fields(**{n: getattr(r, n) for n in FIELD_NAMES}, locations=list(locs))


async def _check_catalog(session: AsyncSession, f: rules.Fields, complete: bool) -> bool:
    """Crop active, variety of that crop, grade known. Returns whether the grade needs a description."""
    crop = await session.get(Crop, f.crop_id) if f.crop_id else None
    if crop is None or not crop.active:
        raise BuyingError("Please choose a crop from the list.", 422, "invalid", "crop_id")
    if f.variety_id:
        v = await session.get(CropVariety, f.variety_id)
        if v is None or v.crop_id != f.crop_id or not v.active:
            raise BuyingError("Please choose a variety of this crop.", 422, "invalid", "variety_id")
    if f.grade_code:
        g = await session.get(Grade, f.grade_code)
        if g is None or not g.active or (g.crop_id and g.crop_id != f.crop_id):
            raise BuyingError("Please choose a grade from the list.", 422, "invalid", "grade_code")
        return g.requires_text
    return False


async def _validated(session: AsyncSession, f: rules.Fields, complete: bool, tz: str) -> tuple[rules.Fields, rules.Normalised]:
    try:
        needs_text = await _check_catalog(session, f, complete)
        f = rules.validate(f, complete=complete, tz=tz, grade_requires_text=needs_text)
        return f, rules.normalise(f)
    except rules.RuleError as e:
        raise BuyingError(str(e), 422, "invalid", e.field) from None


async def _apply(session: AsyncSession, r: BuyingRequest, f: rules.Fields, n: rules.Normalised, tz: str) -> None:
    old_expiry = aware(r.expires_at)
    for name in FIELD_NAMES:
        setattr(r, name, getattr(f, name))
    r.min_qty_kg, r.max_qty_kg = n.min_qty_kg, n.max_qty_kg
    r.price_min_per_kg, r.price_max_per_kg = n.price_min_per_kg, n.price_max_per_kg
    r.expires_at = rules.expires_at(f, tz)
    if r.expires_at != old_expiry:
        r.expiry_warned_at = None  # new dates: warn again before the new expiry
    r.updated_at = utcnow()  # always touch the row, so the version moves even when only locations changed
    if sa_inspect(r).persistent:  # a new request has no locations yet (and must not be flushed early)
        await session.execute(delete(BuyingRequestLocation).where(BuyingRequestLocation.buying_request_id == r.id))
    with session.no_autoflush:  # a new request must not be flushed early (its version would move to 2)
        ix = await area_index(session) if f.locations else None
    for i, text in enumerate(f.locations):
        area = ix.match_text(text, r.country) or ix.find_in(text, r.country)
        session.add(BuyingRequestLocation(buying_request_id=r.id, location_text=text, sort_order=i,
                                          admin_area_id=area.id if area else None))


def snapshot(r: BuyingRequest, locs: list[str]) -> dict:
    out = {}
    for col in BuyingRequest.__table__.columns:
        v = getattr(r, col.name)
        out[col.name] = (v.isoformat() if hasattr(v, "isoformat") else str(v) if isinstance(v, uuid.UUID)
                         else float(v) if hasattr(v, "as_tuple") else v)
    out["locations"] = list(locs)
    return out


async def _history(session: AsyncSession, r: BuyingRequest, change: str, before: str | None, actor: str,
                   user_id: uuid.UUID | None, note: str | None = None) -> None:
    session.add(BuyingRequestHistory(
        buying_request_id=r.id, version=r.version, change_type=change, from_status=before, to_status=r.status,
        data_json=snapshot(r, await locations(session, r.id)), changed_by=user_id, actor=actor, note=note))


async def event(session: AsyncSession, r: BuyingRequest, event_type: str, extra: dict | None = None,
                dedupe_key: str | None = None) -> NotificationEvent | None:
    """The outbox row for the buyer. Only facts go in the payload; app/notify formats the email."""
    if dedupe_key and (await session.execute(
            select(NotificationEvent.id).where(NotificationEvent.dedupe_key == dedupe_key))).first():
        return None
    crop = await session.get(Crop, r.crop_id)
    e = NotificationEvent(
        event_type=event_type, entity_type=ENTITY, entity_id=r.id, recipient_user_id=r.buyer_id, dedupe_key=dedupe_key,
        payload={"request_id": str(r.id), "crop": (crop.names_by_locale or {}).get("en") if crop else r.crop_id,
                 "expires_at": aware(r.expires_at).isoformat() if r.expires_at else None, **(extra or {})})
    session.add(e)
    return e


# ------------------------------------------------------------------ buyer actions
async def create(session: AsyncSession, user: User, f: rules.Fields, submit: bool,
                 renewed_from: BuyingRequest | None = None) -> BuyingRequest:
    b = await buyer_of(session, user)
    require_verified(b, user)
    country = await country_of(session, renewed_from.country if renewed_from else b.country)
    f, n = await _validated(session, f, complete=submit, tz=country.timezone)
    r = BuyingRequest(id=uuid.uuid4(), buyer_id=user.id, country=country.code, currency=country.currency,
                      status=(S.PENDING_REVIEW if submit else S.DRAFT).value,
                      renewed_from_id=renewed_from.id if renewed_from else None)
    session.add(r)
    await _apply(session, r, f, n, country.timezone)
    if submit:
        r.submitted_at = utcnow()
    await flush(session)
    await _history(session, r, "renew" if renewed_from else ("submit" if submit else "create"), None, "buyer", user.id)
    if submit:
        await event(session, r, "buying_request.submitted", {"renewed": renewed_from is not None})
    return r


async def edit(session: AsyncSession, user: User, request_id: uuid.UUID, f: rules.Fields, expected_version: int | None,
               submit: bool = False) -> BuyingRequest:
    b = await buyer_of(session, user)
    require_verified(b, user)
    r = await own_request(session, user, request_id, lock=True)
    check_version(r, expected_version)
    if S(r.status) not in rules.EDITABLE:
        raise BuyingError(f"A {r.status.replace('_', ' ')} request can't be edited.")
    country = await country_of(session, r.country)
    before = r.status
    goes_to_review = S(before) in rules.BACK_TO_REVIEW or (submit and S(before) in rules.SUBMITTABLE)
    complete = before != S.DRAFT or submit
    f, n = await _validated(session, f, complete=complete, tz=country.timezone)
    await _apply(session, r, f, n, country.timezone)
    if goes_to_review:
        r.status, r.submitted_at = S.PENDING_REVIEW.value, utcnow()
    await flush(session)
    if S(before) in rules.BACK_TO_REVIEW:
        await invalidate_for(session, "The buyer edited the request (back in review).", request_id=r.id)
    await _history(session, r, "submit" if goes_to_review and S(before) in rules.SUBMITTABLE else "edit", before,
                   "buyer", user.id)
    if goes_to_review:
        await event(session, r, "buying_request.submitted", {"after_edit": S(before) in rules.BACK_TO_REVIEW})
    return r


async def submit(session: AsyncSession, user: User, request_id: uuid.UUID, expected_version: int | None) -> BuyingRequest:
    r = await own_request(session, user, request_id)
    if S(r.status) not in rules.SUBMITTABLE:
        raise BuyingError(f"A {r.status.replace('_', ' ')} request can't be submitted.")
    return await edit(session, user, request_id, fields_of(r, await locations(session, r.id)), expected_version, True)


async def _status_change(session: AsyncSession, user: User, request_id: uuid.UUID, expected_version: int | None,
                         allowed: set, to: S, change: str, note: str | None = None) -> BuyingRequest:
    b = await buyer_of(session, user)
    require_verified(b, user)
    r = await own_request(session, user, request_id, lock=True)
    check_version(r, expected_version)
    if S(r.status) not in allowed:
        verb = {"pause": "paused", "resume": "resumed", "cancel": "cancelled"}[change]
        raise BuyingError(f"A {r.status.replace('_', ' ')} request can't be {verb}.")
    before = r.status
    r.status, r.updated_at = to.value, utcnow()
    if to == S.CANCELLED:
        r.cancel_reason, r.cancelled_at = note, utcnow()
    await flush(session)
    await _history(session, r, change, before, "buyer", user.id, note)
    if to == S.ACTIVE:
        await trigger(session, "request", r.id, "request_resumed")
    else:
        await invalidate_for(session, {"pause": "The buyer paused the request.",
                                       "cancel": "The buyer cancelled the request."}[change], request_id=r.id)
    return r


async def pause(session, user, request_id, expected_version):
    return await _status_change(session, user, request_id, expected_version, {S.ACTIVE}, S.PAUSED, "pause")


async def resume(session, user, request_id, expected_version):
    r = await own_request(session, user, request_id)
    if r.status == S.PAUSED and r.expires_at is not None and aware(r.expires_at) <= utcnow():
        raise BuyingError("This request has passed its expiry date. Renew it instead.", 409, "expired")
    return await _status_change(session, user, request_id, expected_version, {S.PAUSED}, S.ACTIVE, "resume")


async def cancel(session, user, request_id, expected_version, reason: str | None):
    return await _status_change(session, user, request_id, expected_version, rules.CANCELLABLE, S.CANCELLED, "cancel",
                                rules._text(reason))


async def renew(session: AsyncSession, user: User, request_id: uuid.UUID, f: rules.Fields) -> BuyingRequest:
    """A NEW request copied from the original with the buyer's new dates (and any other changes), submitted for
    review. The original is not changed (it keeps its own expiry)."""
    original = await own_request(session, user, request_id)
    if S(original.status) not in rules.RENEWABLE:
        raise BuyingError(f"A {original.status.replace('_', ' ')} request can't be renewed.")
    return await create(session, user, f, submit=True, renewed_from=original)


# ------------------------------------------------------------------ Ops
async def review(session: AsyncSession, request_id: uuid.UUID, action: ReviewAction, note: str | None,
                 expected_version: int | None, actor: User) -> tuple[BuyingRequest, ReviewActionLog]:
    note = rules._text(note)
    if action == ReviewAction.REJECT and not note:
        raise BuyingError("Please give the reason (it is sent to the buyer).", 422, "note_required", "note")
    if action == ReviewAction.REQUEST_INFO and not note:
        raise BuyingError("Please write what the buyer must change (it is sent to the buyer).", 422, "note_required",
                          "note")
    r = (await session.execute(select(BuyingRequest).where(BuyingRequest.id == request_id).with_for_update())).scalar_one_or_none()
    if r is None:
        raise BuyingError("Buying request not found.", 404, "not_found")
    check_version(r, expected_version)
    if r.status != S.PENDING_REVIEW:
        raise BuyingError(f"This request is {r.status.replace('_', ' ')}; only requests pending review can be decided.")
    if action == ReviewAction.APPROVE:
        b, u = await session.get(Buyer, r.buyer_id), await session.get(User, r.buyer_id)
        if b is None or b.status != BuyerStatus.VERIFIED.value or u is None or not u.is_active:
            raise BuyingError("The buyer is no longer verified, so the request can't be approved.", 409,
                              "buyer_not_verified")
        if r.expires_at is None or aware(r.expires_at) <= utcnow():
            raise BuyingError("The request's dates have passed, so it can't be approved.", 409, "expired")
    before = r.status
    r.status = REVIEW_RESULT[action].value
    r.review_note = None if action == ReviewAction.APPROVE else note
    r.reviewed_by, r.reviewed_at, r.updated_at = actor.id, utcnow(), utcnow()
    await flush(session)
    log_row = ReviewActionLog(entity_type=ReviewEntity.BUYING_REQUEST.value, entity_id=r.id, action=action.value,
                              note=note, requested_fields=None, ops_user_id=str(actor.id))
    session.add(log_row)
    await _history(session, r, action.value, before, "ops", actor.id, note)
    await event(session, r, REVIEW_EVENT[action], {"note": note})
    if action == ReviewAction.APPROVE:
        await trigger(session, "request", r.id, "request_renewal_approved" if r.renewed_from_id else "request_approved")
    await session.flush()
    log.info("buying request reviewed", extra={"request": str(r.id), "action": action.value, "by": str(actor.id)})
    return r, log_row


# ------------------------------------------------------------------ the hourly job
async def expire_due(session: AsyncSession, now: datetime | None = None, limit: int = 500) -> int:
    """active / paused / pending_review / needs_info requests past their expiry → expired (+ history, event)."""
    now = (now or utcnow()).astimezone(UTC)
    rows = (await session.execute(
        select(BuyingRequest).where(BuyingRequest.status.in_([s.value for s in rules.EXPIRABLE]),
                                    BuyingRequest.expires_at <= now)
        .order_by(BuyingRequest.expires_at).limit(limit).with_for_update(skip_locked=True)
    )).scalars().all()
    for r in rows:
        before = r.status
        r.status, r.updated_at = S.EXPIRED.value, now
        await flush(session)
        await _history(session, r, "expire", before, "system", None)
        await event(session, r, "buying_request.expired", dedupe_key=f"expired:{r.id}")
        await invalidate_for(session, "The buying request expired.", request_id=r.id, expired=True)
    return len(rows)


async def warn_expiring(session: AsyncSession, now: datetime | None = None, limit: int = 500) -> int:
    """One "expires in 3 days" event per expiry date for active / paused requests. The flag is set without
    changing the version (the buyer's open page stays valid)."""
    now = (now or utcnow()).astimezone(UTC)
    rows = (await session.execute(
        select(BuyingRequest).where(BuyingRequest.status.in_([S.ACTIVE.value, S.PAUSED.value]),
                                    BuyingRequest.expires_at > now,
                                    BuyingRequest.expires_at <= now + timedelta(days=rules.EXPIRY_WARNING_DAYS),
                                    BuyingRequest.expiry_warned_at.is_(None))
        .limit(limit).with_for_update(skip_locked=True)
    )).scalars().all()
    for r in rows:
        await event(session, r, "buying_request.expiring_soon",
                    dedupe_key=f"expiring:{r.id}:{aware(r.expires_at).isoformat()}")
        await session.execute(update(BuyingRequest).where(BuyingRequest.id == r.id).values(expiry_warned_at=now)
                              .execution_options(synchronize_session=False))
    return len(rows)
