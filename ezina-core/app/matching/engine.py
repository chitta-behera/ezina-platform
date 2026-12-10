"""The matching engine: builds both sides from the database, evaluates pairs with `rules.evaluate`, and keeps exactly
one `matches` row per (crop registration, buying request) up to date.

- `match_crop` / `match_request` / `match_farmer` / `match_buyer`: one record against every eligible record on the
  other side (run from the trigger queue, never inside a request).
- `rematch_all`: the nightly backup (every eligible request against every eligible crop; also re-scores).
- `sweep`: open matches whose pair is no longer eligible → `invalidated` (or `expired`), pending farmer messages
  cancelled.
Re-running any of them changes nothing unless the inputs changed.
"""
from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.buying.models import BuyingRequest, BuyingRequestLocation
from app.buying.views import Lookups, qty_text
from app.database import utcnow
from app.geo.models import AdminArea
from app.geo.resolve import AreaIndex
from app.matching import config as cfg_mod
from app.matching import eligibility as el
from app.matching import rules
from app.matching.models import OPEN, REVIVABLE, Match, MatchEvent, MatchStatus, MatchTrigger
from ezina_domain.models import CropRegistration, Farmer, FarmerMatchNotification

log = logging.getLogger("ezina.core.matching")
S = MatchStatus
BELOW_THRESHOLD = "The score fell below the match threshold."


@dataclass
class Counts:
    created: int = 0
    updated: int = 0
    revived: int = 0
    invalidated: int = 0
    expired: int = 0
    skipped: int = 0
    errors: list[str] = field(default_factory=list)

    def add(self, other: "Counts") -> None:
        for k in ("created", "updated", "revived", "invalidated", "expired", "skipped"):
            setattr(self, k, getattr(self, k) + getattr(other, k))
        self.errors += other.errors

    def as_dict(self) -> dict:
        return {"created": self.created, "updated": self.updated, "revived": self.revived,
                "invalidated": self.invalidated, "expired": self.expired, "skipped": self.skipped}


@dataclass
class Context:
    cfg: cfg_mod.Config
    ix: AreaIndex
    lk: Lookups
    now: datetime

    @classmethod
    async def load(cls, session: AsyncSession, now: datetime | None = None) -> "Context":
        areas = (await session.execute(select(AdminArea).where(AdminArea.active.is_(True)))).scalars().all()
        return cls(await cfg_mod.load(session), AreaIndex.build(areas), await Lookups.load(session), now or utcnow())


async def area_index(session: AsyncSession) -> AreaIndex:
    areas = (await session.execute(select(AdminArea).where(AdminArea.active.is_(True)))).scalars().all()
    return AreaIndex.build(areas)


# ------------------------------------------------------------------ the two sides
def farm_location(crop: CropRegistration, farmer: Farmer, ix: AreaIndex):
    """(area, point): the field's pin (else the farmer's address pin) and the area named in the address; when both
    exist and disagree on the county, the pin wins."""
    country = farmer.country
    point = ((crop.latitude, crop.longitude) if crop.latitude is not None and crop.longitude is not None
             else (farmer.address_lat, farmer.address_lng) if farmer.address_lat is not None
             and farmer.address_lng is not None else None)
    by_text = ix.find_in(farmer.address_text, country)
    by_pin = ix.nearest(point[0], point[1], country) if point else None
    if by_text is not None and (by_pin is None or ix.county_of(by_text).id == by_pin.id):
        area = by_text
    else:
        area = by_pin or by_text
    return area, point


def crop_side(crop: CropRegistration, farmer: Farmer, ix: AreaIndex, lk: Lookups) -> rules.CropSide:
    area, point = farm_location(crop, farmer, ix)
    return rules.CropSide(
        id=crop.id, crop_id=crop.crop_id, country=farmer.country, harvest_month=crop.expected_harvest_month,
        sale_qty_kg=float(crop.sale_qty_kg or 0), variety_id=crop.variety_id,
        variety_name=lk.varieties.get(crop.variety_id or "") if crop.variety_id else None,
        variety_other_text=crop.variety_other_text, variety_unknown=bool(crop.variety_unknown), area=area,
        point=point, address_text=farmer.address_text, version=crop.version)


def request_side(r: BuyingRequest, locs: list[BuyingRequestLocation], ix: AreaIndex, lk: Lookups) -> rules.RequestSide | None:
    period = rules.request_period(r.frequency, r.delivery_date_from, r.delivery_date_to, r.start_date, r.end_date)
    if period is None or r.min_qty_kg is None or r.max_qty_kg is None:
        return None
    per = {"weekly": " per week", "monthly": " per month"}.get(r.frequency or "", "")
    return rules.RequestSide(
        id=r.id, crop_id=r.crop_id, country=r.country, start=period[0], end=period[1], min_kg=float(r.min_qty_kg),
        max_kg=float(r.max_qty_kg), recurring=r.frequency != "one_time", per=per, variety_any=bool(r.variety_any),
        variety_id=r.variety_id, variety_name=lk.varieties.get(r.variety_id or "") if r.variety_id else None,
        variety_other_text=r.variety_other_text, grade_code=r.grade_code, grade_label=lk.grade(r),
        areas=[(loc.location_text, ix.get(loc.admin_area_id) or ix.match_text(loc.location_text, r.country))
               for loc in locs],
        version=r.version)


def snapshot(c: rules.CropSide, r: rules.RequestSide, req: BuyingRequest) -> dict:
    return {
        "crop": {"version": c.version, "harvest_month": c.harvest_month.isoformat(), "sale_qty_kg": c.sale_qty_kg,
                 "variety_id": c.variety_id, "area_id": c.area.id if c.area else None},
        "request": {"version": r.version, "min_qty_kg": r.min_kg, "max_qty_kg": r.max_kg,
                    "start": r.start.isoformat(), "end": r.end.isoformat(), "quantity_text": qty_text(req),
                    "price_min_per_kg": float(req.price_min_per_kg) if req.price_min_per_kg is not None else None,
                    "price_max_per_kg": float(req.price_max_per_kg) if req.price_max_per_kg is not None else None,
                    "currency": req.currency},
    }


# ------------------------------------------------------------------ one pair
def add_event(session: AsyncSession, m: Match, event: str, before: str | None, actor: str = "system",
              actor_id: str | None = None, note: str | None = None) -> None:
    session.add(MatchEvent(match_id=m.id, event=event, from_status=before, to_status=m.status, actor=actor,
                           actor_id=actor_id, note=note))


async def cancel_pending_notifications(session: AsyncSession, match_id: uuid.UUID, why: str) -> None:
    await session.execute(
        update(FarmerMatchNotification)
        .where(FarmerMatchNotification.match_id == match_id, FarmerMatchNotification.status == "pending")
        .values(status="cancelled", result=f"cancelled:{why}"[:60], updated_at=utcnow())
        .execution_options(synchronize_session=False))


def _reset_progress(m: Match) -> None:
    m.ops_reviewed_by = m.ops_reviewed_at = None
    m.notified_farmer_at = m.notified_buyer_at = m.buyer_digest_at = None
    m.farmer_response = m.farmer_responded_at = m.buyer_response = m.buyer_responded_at = None
    m.declined_by = None


async def close(session: AsyncSession, m: Match, reason: str, expired: bool = False) -> None:
    """An open match whose pair stopped being eligible (or scores too low now)."""
    before = m.status
    m.status = (S.EXPIRED if expired else S.INVALIDATED).value
    m.status_reason = reason
    add_event(session, m, "expired" if expired else "invalidated", before, note=reason)
    await cancel_pending_notifications(session, m.id, "expired" if expired else "invalidated")


async def upsert(session: AsyncSession, c: rules.CropSide, r: rules.RequestSide, req: BuyingRequest,
                 crop: CropRegistration, ctx: Context, counts: Counts) -> Match | None:
    ev = rules.evaluate(c, r, ctx.cfg, ctx.ix)
    m = (await session.execute(
        select(Match).where(Match.crop_registration_id == c.id, Match.buying_request_id == r.id).with_for_update()
    )).scalar_one_or_none()
    fails = isinstance(ev, rules.Skip) or ev.score < ctx.cfg.threshold
    if fails:
        if m is not None and S(m.status) in OPEN:
            await close(session, m, ev.reason if isinstance(ev, rules.Skip) else BELOW_THRESHOLD)
            counts.invalidated += 1
        else:
            counts.skipped += 1
        return m
    values = dict(score=ev.score, score_breakdown=ev.breakdown, reasons=ev.reasons, flags=ev.flags,
                  crop_version=c.version, request_version=r.version, snapshot=snapshot(c, r, req),
                  farm_area_id=c.area.id if c.area else None, last_scored_at=ctx.now)
    if m is None:
        m = Match(id=uuid.uuid4(), crop_registration_id=c.id, buying_request_id=r.id, farmer_id=crop.farmer_id,
                  buyer_id=req.buyer_id, crop_id=req.crop_id, country=req.country, status=S.SUGGESTED.value,
                  **values)
        session.add(m)
        await session.flush()
        add_event(session, m, "created", None, note=f"Score {ev.score}")
        counts.created += 1
        return m
    status = S(m.status)
    if status not in OPEN and status not in REVIVABLE:
        return m  # rejected by Ops, declined or connected: final
    before = m.status
    terms_changed = (m.crop_version, m.request_version) != (c.version, r.version)
    old_score = m.score
    for k, v in values.items():
        setattr(m, k, v)
    if status in REVIVABLE:
        m.status, m.status_reason = S.SUGGESTED.value, None
        _reset_progress(m)
        add_event(session, m, "rematched", before, note=f"Eligible again. Score {ev.score}")
        counts.revived += 1
    elif terms_changed and status != S.SUGGESTED:
        # the crop or the request changed since Ops approved: review again (and tell the farmer again)
        m.status, m.status_reason = S.SUGGESTED.value, "The crop or the request changed."
        _reset_progress(m)
        await cancel_pending_notifications(session, m.id, "terms_changed")
        add_event(session, m, "terms_changed", before, note=f"Back to review. Score {ev.score}")
        counts.updated += 1
    elif old_score != ev.score or terms_changed:
        add_event(session, m, "rescored", before, note=f"Score {old_score} → {ev.score}")
        counts.updated += 1
    await session.flush()
    return m


# ------------------------------------------------------------------ one record against the other side
async def _locations(session: AsyncSession, request_ids: list) -> dict:
    out: dict = {}
    if not request_ids:
        return out
    rows = (await session.execute(select(BuyingRequestLocation).where(
        BuyingRequestLocation.buying_request_id.in_(request_ids)).order_by(BuyingRequestLocation.sort_order))).scalars()
    for loc in rows:
        out.setdefault(loc.buying_request_id, []).append(loc)
    return out


async def _crops_with_farmers(session: AsyncSession, stmt) -> list[tuple[CropRegistration, Farmer]]:
    crops = (await session.execute(stmt)).scalars().all()
    farmers = {f.id: f for f in (await session.execute(
        select(Farmer).where(Farmer.id.in_({c.farmer_id for c in crops})))).scalars()} if crops else {}
    return [(c, farmers[c.farmer_id]) for c in crops if c.farmer_id in farmers]


async def _pairs(session: AsyncSession, crops: list[tuple[CropRegistration, Farmer]], requests: list[BuyingRequest],
                 ctx: Context) -> Counts:
    counts = Counts()
    locs = await _locations(session, [r.id for r in requests])
    rsides = [(req, request_side(req, locs.get(req.id, []), ctx.ix, ctx.lk)) for req in requests]
    for crop, farmer in crops:
        cs = crop_side(crop, farmer, ctx.ix, ctx.lk)
        for req, rs in rsides:
            if rs is None or rs.crop_id != cs.crop_id:
                continue
            await upsert(session, cs, rs, req, crop, ctx, counts)
    return counts


async def match_crop(session: AsyncSession, crop_id: uuid.UUID, ctx: Context) -> Counts:
    crops = await _crops_with_farmers(session, el.eligible_crop_registrations().where(CropRegistration.id == crop_id))
    if not crops:
        return Counts()
    requests = (await session.execute(
        el.eligible_buying_requests(ctx.now).where(BuyingRequest.crop_id == crops[0][0].crop_id))).scalars().all()
    return await _pairs(session, crops, list(requests), ctx)


async def match_request(session: AsyncSession, request_id: uuid.UUID, ctx: Context) -> Counts:
    req = (await session.execute(
        el.eligible_buying_requests(ctx.now).where(BuyingRequest.id == request_id))).scalar_one_or_none()
    if req is None:
        return Counts()
    crops = await _crops_with_farmers(session, el.eligible_crop_registrations().where(
        CropRegistration.crop_id == req.crop_id))
    return await _pairs(session, crops, [req], ctx)


async def match_farmer(session: AsyncSession, farmer_id: uuid.UUID, ctx: Context) -> Counts:
    counts = Counts()
    ids = (await session.execute(el.eligible_crop_registrations().where(CropRegistration.farmer_id == farmer_id)
                                 .with_only_columns(CropRegistration.id))).scalars().all()
    for cid in ids:
        counts.add(await match_crop(session, cid, ctx))
    return counts


async def match_buyer(session: AsyncSession, buyer_id: uuid.UUID, ctx: Context) -> Counts:
    counts = Counts()
    ids = (await session.execute(el.eligible_buying_requests(ctx.now).where(BuyingRequest.buyer_id == buyer_id)
                                 .with_only_columns(BuyingRequest.id))).scalars().all()
    for rid in ids:
        counts.add(await match_request(session, rid, ctx))
    return counts


async def rematch_all(session: AsyncSession, ctx: Context) -> Counts:
    """Every eligible request against every eligible crop of the same crop type (the nightly backup)."""
    requests = list((await session.execute(el.eligible_buying_requests(ctx.now))).scalars().all())
    crop_ids = {r.crop_id for r in requests}
    if not crop_ids:
        return Counts()
    crops = await _crops_with_farmers(session, el.eligible_crop_registrations().where(
        CropRegistration.crop_id.in_(crop_ids)))
    return await _pairs(session, crops, requests, ctx)


# ------------------------------------------------------------------ invalidation sweep
async def sweep(session: AsyncSession, now: datetime | None = None, limit: int = 1000) -> Counts:
    now = now or utcnow()
    counts = Counts()
    crops, reqs = await el.eligible_pair_ids(session, now)
    rows = (await session.execute(
        select(Match).where(Match.status.in_([s.value for s in OPEN])).limit(limit).with_for_update(skip_locked=True)
    )).scalars().all()
    for m in rows:
        if m.crop_registration_id in crops and m.buying_request_id in reqs:
            continue
        reason, expired = await el.pair_ineligible_reason(session, m.crop_registration_id, m.buying_request_id, now)
        if reason is None:
            continue
        await close(session, m, reason, expired)
        if expired:
            counts.expired += 1
        else:
            counts.invalidated += 1
    await session.flush()
    return counts


# ------------------------------------------------------------------ triggers
async def trigger(session: AsyncSession, entity_type: str, entity_id: uuid.UUID, reason: str) -> None:
    """Queue "match this record" (call in the transaction that made it eligible)."""
    session.add(MatchTrigger(entity_type=entity_type, entity_id=entity_id, reason=reason))


async def process_triggers(session: AsyncSession, ctx: Context, limit: int = 50) -> tuple[int, Counts]:
    rows = (await session.execute(
        select(MatchTrigger).where(MatchTrigger.processed_at.is_(None)).order_by(MatchTrigger.created_at)
        .limit(limit).with_for_update(skip_locked=True))).scalars().all()
    counts = Counts()
    done: set[tuple[str, uuid.UUID]] = set()
    run = {"crop": match_crop, "request": match_request, "farmer": match_farmer, "buyer": match_buyer}
    for t in rows:
        key = (t.entity_type, t.entity_id)
        if key not in done:
            try:
                async with session.begin_nested():
                    counts.add(await run[t.entity_type](session, t.entity_id, ctx))
            except Exception as e:  # one bad record must not block the queue
                log.exception("matching trigger failed", extra={"trigger": str(t.id)})
                t.error = f"{type(e).__name__}: {str(e)[:300]}"
                counts.errors.append(t.error)
            done.add(key)
        t.processed_at = utcnow()
    await session.flush()
    return len(rows), counts


def harvest(d: date | None) -> str | None:
    return rules.month_label(d) if d else None


async def invalidate_for(session: AsyncSession, reason: str, *, crop_id=None, request_id=None, farmer_id=None,
                         buyer_id=None, expired: bool = False) -> int:
    """Close the open matches of a record that just stopped being eligible (in the same transaction as the change).
    Changes made in ezina-connect (crop edits / deletes) are caught by the sweep instead."""
    cond = (Match.crop_registration_id == crop_id if crop_id else Match.buying_request_id == request_id
            if request_id else Match.farmer_id == farmer_id if farmer_id else Match.buyer_id == buyer_id)
    rows = (await session.execute(select(Match).where(cond, Match.status.in_([s.value for s in OPEN]))
                                  .with_for_update())).scalars().all()
    for m in rows:
        await close(session, m, reason, expired)
    if rows:
        await session.flush()
    return len(rows)
