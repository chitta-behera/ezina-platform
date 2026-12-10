"""Background jobs, started with the app (not in tests, which call `run_job` / the functions directly).

| job | when | what |
|---|---|---|
| expiry | every CORE_EXPIRY_JOB_SECONDS | buying requests: expire, then warn "expires in 3 days" |
| emails | every CORE_EMAIL_POLL_SECONDS | send `notification_events` emails |
| match_triggers | every CORE_MATCH_TRIGGER_SECONDS | match records that just became eligible |
| match_sweep | every CORE_MATCH_SWEEP_SECONDS | invalidate stale matches, auto-approve (if on), queue farmer messages |
| match_nightly, buyer_digest, price_aggregation | daily at CORE_NIGHTLY_HOUR (CORE_NIGHTLY_TIMEZONE) | re-check all pairs, buyers' match emails, price statistics |

Each job takes a lease in `job_locks` (one run at a time, also across instances) and records a `job_runs` row
(start / end, counts, error) — the frequent jobs only when they did something. All are safe to re-run.
"""
from __future__ import annotations

import asyncio
import logging
import os
import socket
import uuid
from collections.abc import Awaitable, Callable
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.buying import service as buying
from app.container import Container
from app.database import aware, utcnow
from app.matching import engine, service as matching
from app.matching.models import JobLock, JobRun
from app.notify.dispatcher import process_due

log = logging.getLogger("ezina.core.jobs")
HOLDER = f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:6]}"
JobFn = Callable[[Container], Awaitable[dict]]


# ------------------------------------------------------------------ lock + run record
async def acquire(c: Container, name: str, lease_seconds: int) -> bool:
    now = utcnow()
    async with c.db.sessionmaker() as s:
        try:
            async with s.begin():
                row = (await s.execute(select(JobLock).where(JobLock.name == name).with_for_update())).scalar_one_or_none()
                if row is None:
                    s.add(JobLock(name=name, holder=HOLDER, locked_until=now + timedelta(seconds=lease_seconds)))
                    return True
                if row.locked_until is not None and aware(row.locked_until) > now and row.holder != HOLDER:
                    return False
                row.holder, row.locked_until = HOLDER, now + timedelta(seconds=lease_seconds)
                return True
        except IntegrityError:  # another instance inserted the row first
            return False


async def release(c: Container, name: str) -> None:
    async with c.db.sessionmaker() as s, s.begin():
        row = await s.get(JobLock, name)
        if row is not None and row.holder == HOLDER:
            row.locked_until = None


async def run_job(c: Container, name: str, fn: JobFn, lease_seconds: int = 1800, record: str = "always",
                  params: dict | None = None) -> dict | None:
    """Run `fn` under the job's lock. record: 'always' | 'if_work' (only when the counts are not all zero)."""
    if not await acquire(c, name, lease_seconds):
        log.info("job %s is already running elsewhere: skipped", name)
        return None
    started = utcnow()
    try:
        counts = await fn(c)
        status, error = "ok", None
    except Exception as e:
        log.exception("job %s failed", name)
        counts, status, error = {}, "failed", f"{type(e).__name__}: {str(e)[:500]}"
    finally:
        await release(c, name)
    busy = any(v for v in counts.values() if isinstance(v, int | float)) or counts.get("errors")
    if record == "always" or busy or status == "failed":
        async with c.db.sessionmaker() as s, s.begin():
            s.add(JobRun(job=name, started_at=started, finished_at=utcnow(), status=status, counts=counts,
                         error=error, params=params or {}))
        log.info("job %s %s in %.1fs: %s", name, status, (utcnow() - started).total_seconds(), counts)
    return counts


# ------------------------------------------------------------------ the jobs
async def job_expiry(c: Container) -> dict:
    async with c.db.sessionmaker() as s, s.begin():
        expired = await buying.expire_due(s)
    async with c.db.sessionmaker() as s, s.begin():
        warned = await buying.warn_expiring(s)
    return {"expired": expired, "warned": warned}


async def job_match_triggers(c: Container) -> dict:
    total, counts = 0, engine.Counts()
    while True:
        async with c.db.sessionmaker() as s, s.begin():
            ctx = await engine.Context.load(s)
            n, part = await engine.process_triggers(s, ctx)
        total += n
        counts.add(part)
        if n == 0:
            break
    return {"triggers": total, **counts.as_dict(), "errors": counts.errors[:20]}


async def job_match_sweep(c: Container) -> dict:
    async with c.db.sessionmaker() as s, s.begin():
        swept = await engine.sweep(s)
    async with c.db.sessionmaker() as s, s.begin():
        cfg = (await engine.Context.load(s)).cfg
        auto = await matching.auto_approve(s, cfg)
    async with c.db.sessionmaker() as s, s.begin():
        queued = await matching.queue_farmer_notifications(s, cfg)
    return {"invalidated": swept.invalidated, "expired": swept.expired, "auto_approved": auto,
            "notifications_queued": queued["queued"], "waiting_daily_limit": queued["waiting"],
            "invalidated_before_notify": queued["invalidated"]}


async def job_match_nightly(c: Container) -> dict:
    async with c.db.sessionmaker() as s, s.begin():
        swept = await engine.sweep(s)
    async with c.db.sessionmaker() as s, s.begin():
        counts = await engine.rematch_all(s, await engine.Context.load(s))
    return {**counts.as_dict(), "invalidated": counts.invalidated + swept.invalidated,
            "expired": swept.expired}


async def job_buyer_digest(c: Container) -> dict:
    async with c.db.sessionmaker() as s, s.begin():
        return {"emails": await matching.buyer_digests(s)}


def price_job(start: date | None = None, end: date | None = None) -> JobFn:
    async def fn(c: Container) -> dict:
        from app.prices import aggregate
        today = utcnow().date()
        lo, hi = start or today - timedelta(days=c.settings.core_price_days), end or today
        async with c.db.sessionmaker() as s, s.begin():
            ctx = await engine.Context.load(s)
            return await aggregate.run(s, lo, hi, ctx.cfg, ctx.ix)
    return fn


NIGHTLY: list[tuple[str, Callable[[], JobFn]]] = [
    ("match_nightly", lambda: job_match_nightly),
    ("buyer_digest", lambda: job_buyer_digest),
    ("price_aggregation", lambda: price_job()),
]
MANUAL: dict[str, Callable[..., JobFn]] = {
    "expiry": lambda **_: job_expiry, "match_triggers": lambda **_: job_match_triggers,
    "match_sweep": lambda **_: job_match_sweep, "match_nightly": lambda **_: job_match_nightly,
    "buyer_digest": lambda **_: job_buyer_digest,
    "price_aggregation": lambda start=None, end=None, **_: price_job(start, end),
}


def nightly_due_since(now: datetime, hour: int, tz: str) -> datetime | None:
    """The scheduled time today (local), if it has passed; else None."""
    local = now.astimezone(ZoneInfo(tz))
    at = local.replace(hour=hour, minute=0, second=0, microsecond=0)
    return at if local >= at else None


async def nightly_done(c: Container, job: str, since: datetime) -> bool:
    async with c.db.sessionmaker() as s:
        return (await s.execute(select(JobRun.id).where(JobRun.job == job, JobRun.status == "ok",
                                                         JobRun.started_at >= since).limit(1))).first() is not None


# ------------------------------------------------------------------ the loops
class Jobs:
    def __init__(self, c: Container):
        self.c = c
        self.tasks: list[asyncio.Task] = []

    def start(self) -> None:
        st = self.c.settings
        if not st.core_jobs_enabled or self.tasks:
            return
        every = [
            ("expiry", job_expiry, st.core_expiry_job_seconds, "always"),
            ("match_triggers", job_match_triggers, st.core_match_trigger_seconds, "if_work"),
            ("match_sweep", job_match_sweep, st.core_match_sweep_seconds, "if_work"),
        ]
        self.tasks = [asyncio.create_task(self._loop(n, fn, sec, rec), name=n) for n, fn, sec, rec in every]
        self.tasks.append(asyncio.create_task(self._emails(), name="emails"))
        self.tasks.append(asyncio.create_task(self._nightly(), name="nightly"))

    async def _loop(self, name: str, fn: JobFn, every: float, record: str) -> None:
        while True:
            await run_job(self.c, name, fn, lease_seconds=max(int(every) * 4, 600), record=record)
            await asyncio.sleep(every)

    async def _emails(self) -> None:
        while True:
            try:
                while await process_due(self.c):
                    pass
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("email sender failed")
            await asyncio.sleep(self.c.settings.core_email_poll_seconds)

    async def _nightly(self) -> None:
        st = self.c.settings
        while True:
            try:
                since = nightly_due_since(utcnow(), st.core_nightly_hour, st.core_nightly_timezone)
                if since is not None:
                    for name, make in NIGHTLY:
                        if not await nightly_done(self.c, name, since):
                            await run_job(self.c, name, make(), lease_seconds=7200)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("nightly scheduler failed")
            await asyncio.sleep(300)

    async def stop(self) -> None:
        for t in self.tasks:
            t.cancel()
        for t in self.tasks:
            try:
                await t
            except asyncio.CancelledError:
                pass
        self.tasks = []
