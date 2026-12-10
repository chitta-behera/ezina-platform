"""Sends due `notification_events` as emails: claims rows (FOR UPDATE SKIP LOCKED + a lease, so several instances
never send one twice), renders and sends each, then marks it sent / skipped / failed. A failed send is retried with
exponential backoff; after CORE_EMAIL_MAX_ATTEMPTS it is `failed` and logged. The change that raised the event is
never undone."""
from __future__ import annotations

import logging
from datetime import timedelta

from sqlalchemy import select

from app.buying.models import BuyingRequest, Country, NotificationEvent
from app.container import Container
from app.database import utcnow
from app.models import User
from app.notify.emails import render

log = logging.getLogger("ezina.core.notify")


async def _claim(c: Container, limit: int) -> list:
    async with c.db.sessionmaker() as session, session.begin():
        now = utcnow()
        rows = (await session.execute(
            select(NotificationEvent).where(NotificationEvent.status == "pending", NotificationEvent.next_attempt_at <= now)
            .order_by(NotificationEvent.next_attempt_at, NotificationEvent.created_at).limit(limit)
            .with_for_update(skip_locked=True)
        )).scalars().all()
        for e in rows:
            e.next_attempt_at = now + timedelta(seconds=c.settings.core_email_claim_seconds)
        return [e.id for e in rows]


def _retry_or_fail(e: NotificationEvent, error: str, c: Container) -> None:
    s = c.settings
    e.attempts = (e.attempts or 0) + 1
    e.last_error = error[:500]
    if e.attempts >= s.core_email_max_attempts:
        e.status = "failed"
        log.error("notification failed, giving up: %s (%s attempts)", e.event_type, e.attempts,
                  extra={"event": str(e.id)})
        return
    delay = min(s.core_email_retry_base_seconds * 2 ** (e.attempts - 1), s.core_email_retry_max_seconds)
    e.next_attempt_at = utcnow() + timedelta(seconds=delay)
    log.warning("notification not sent, will retry in %ss: %s", delay, e.event_type, extra={"event": str(e.id)})


async def _process(c: Container, event_id) -> None:
    async with c.db.sessionmaker() as session, session.begin():
        e = await session.get(NotificationEvent, event_id)
        if e is None or e.status != "pending":
            return
        user = await session.get(User, e.recipient_user_id)
        if user is None or not user.is_active:
            e.status, e.last_error = "skipped", "recipient inactive"
            return
        tz = None
        if e.entity_type == "buying_request":
            r = await session.get(BuyingRequest, e.entity_id)
            country = await session.get(Country, r.country) if r else None
            tz = country.timezone if country else None
        email = render(e.event_type, e.payload or {}, user.email, user.first_name, c.settings.console_url, tz)
        if email is None:
            e.status = "skipped"
            return
        try:
            ok = await c.mailer.send(email)  # never raises; False when SMTP refused it
        except Exception as ex:  # defensive
            ok, err = False, f"{type(ex).__name__}: {ex}"
        else:
            err = "SMTP send failed (see the log)"
        if ok:
            e.status, e.sent_at, e.last_error = "sent", utcnow(), None
            e.attempts = (e.attempts or 0) + 1
        else:
            _retry_or_fail(e, err, c)


async def process_due(c: Container, limit: int = 50) -> int:
    ids = await _claim(c, limit)
    for i in ids:
        try:
            await _process(c, i)
        except Exception:
            log.exception("notification processing failed", extra={"event": str(i)})
    return len(ids)
