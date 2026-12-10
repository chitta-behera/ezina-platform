"""Price sources. Each one turns its records into `price_observations` (normalised per kg, country currency).

- `OfferSource`: buying requests that were approved. For every week a request was live (from its approval until it
  was edited, cancelled or expired; paused counts as live), one observation per resolved sourcing area at the
  midpoint of its per-kg price range (taken from the approved snapshot). Rebuilt for any date range.
- `DealSource`: agreed prices of orders / deals. There are none yet; when they exist, return them here and nothing
  else changes (they are weighted with `price_deal_weight` in the combined figure).
- Market data is not rebuilt: it is written by the CSV import (`app/prices/imports.py`), and later by API adapters
  implementing `MarketAdapter` (e.g. KAMIS for Kenya, Agmarknet for India).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Protocol

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.buying.models import BuyingRequest, BuyingRequestHistory, BuyingRequestLocation
from app.database import aware, utcnow
from app.prices.models import PriceObservation
from app.prices.stats import d4, week_start

LIVE = {"active", "paused"}


@dataclass
class Interval:
    start: date
    end: date
    snapshot: dict


class PriceSource(Protocol):
    name: str

    async def rebuild(self, session: AsyncSession, start: date, end: date) -> int:
        """Replace this source's observations dated within [start, end] (start is a Monday); returns how many."""


class MarketAdapter(Protocol):
    """An external market-price feed (e.g. KAMIS, Agmarknet): rows in the CSV import's shape."""
    name: str

    async def fetch(self, country: str, start: date, end: date) -> list[dict]: ...


def live_intervals(history: list[BuyingRequestHistory], expires_at: datetime | None, today: date) -> list[Interval]:
    """Periods a request was approved and live, from its history (oldest first)."""
    out: list[Interval] = []
    open_at: date | None = None
    snap: dict | None = None
    for h in history:
        at = aware(h.created_at).date()
        if h.to_status == "active" and h.change_type == "approve":
            if open_at is None:
                open_at = at
            snap = h.data_json or {}
        elif h.to_status not in LIVE and open_at is not None:
            out.append(Interval(open_at, at, snap or {}))
            open_at, snap = None, None
    if open_at is not None:
        end = min(today, aware(expires_at).date()) if expires_at else today
        if end >= open_at:
            out.append(Interval(open_at, end, snap or {}))
    return out


class OfferSource:
    name = "offers"

    async def rebuild(self, session: AsyncSession, start: date, end: date) -> int:
        await session.execute(delete(PriceObservation).where(
            PriceObservation.source == "offers", PriceObservation.observed_at >= start,
            PriceObservation.observed_at <= end))
        ids = (await session.execute(select(BuyingRequestHistory.buying_request_id).where(
            BuyingRequestHistory.change_type == "approve").distinct())).scalars().all()
        today, n = utcnow().date(), 0
        for rid in ids:
            r = await session.get(BuyingRequest, rid)
            if r is None:
                continue
            hist = (await session.execute(select(BuyingRequestHistory).where(
                BuyingRequestHistory.buying_request_id == rid).order_by(BuyingRequestHistory.created_at))).scalars().all()
            locs = (await session.execute(select(BuyingRequestLocation.admin_area_id).where(
                BuyingRequestLocation.buying_request_id == rid))).scalars().all()
            areas = sorted({a for a in locs if a}) or [None]
            for iv in live_intervals(list(hist), r.expires_at, today):
                lo, hi = iv.snapshot.get("price_min_per_kg"), iv.snapshot.get("price_max_per_kg")
                if lo is None or hi is None:
                    continue
                mid = (float(lo) + float(hi)) / 2
                if mid <= 0:
                    continue
                week = max(week_start(iv.start), start)  # `start` is a Monday (see aggregate.run)
                last = min(iv.end, end)
                while week <= last:
                    for area in areas:
                        session.add(PriceObservation(
                            source="offers", source_ref_id=str(rid), country=r.country, crop_id=r.crop_id,
                            variety_id=iv.snapshot.get("variety_id"), grade=iv.snapshot.get("grade_code") or "any",
                            admin_area_id=area, price_per_kg=d4(mid), currency=r.currency, observed_at=week,
                            buyer_id=r.buyer_id))
                        n += 1
                    week += timedelta(days=7)
        await session.flush()
        return n


class DealSource:
    name = "deals"

    async def rebuild(self, session: AsyncSession, start: date, end: date) -> int:
        return 0  # no orders / deals yet


REBUILT: list[PriceSource] = [OfferSource(), DealSource()]
