"""The daily price aggregation (nightly; safe to re-run for any date range).

1. Rebuild the offer (and deal) observations of the range.
2. Group every observation by country, crop, grade (its own and 'any'), area (its own, the parent area, and '*' the
   whole country) and period (week, month).
3. Per group and source: median, p25, p75, min, max, counts, distinct buyers, change vs the previous period. One value
   per record (request / import row) per group, so a request live all month counts once in the month.
4. A buyer-offer (or deal) figure is published only with at least `price_min_buyers` distinct buyers; the combined
   figure leaves out unpublished offers / deals. Currencies are never mixed (one country = one currency).
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import and_, delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import utcnow
from app.geo.resolve import AreaIndex
from app.matching.config import Config
from app.prices.models import PriceObservation, PriceStat
from app.prices.sources import REBUILT
from app.prices.stats import d4, month_start, previous_period, summary, week_start

GroupKey = tuple[str, str, str, str, str, date]  # country, crop, grade, area_key, period_type, period_start


@dataclass
class Group:
    area_level: int
    currency: str
    # source -> ref -> (values, buyer)
    refs: dict = field(default_factory=lambda: defaultdict(dict))


def periods_of(d: date) -> list[tuple[str, date]]:
    return [("week", week_start(d)), ("month", month_start(d))]


def range_bounds(start: date, end: date) -> tuple[date, date]:
    """Whole weeks and months covering [start, end]."""
    lo = min(week_start(start), month_start(start))
    nxt = (end.replace(day=28) + timedelta(days=4)).replace(day=1)
    hi = max(week_start(end) + timedelta(days=6), nxt - timedelta(days=1))
    return lo, hi


def area_keys(area_id: str | None, ix: AreaIndex) -> list[tuple[str, int]]:
    out = [("*", 0)]
    a = ix.get(area_id)
    if a is not None:
        out.append((a.id, a.level))
        if a.parent_id:
            out.append((a.parent_id, 1))
    return out


def build_groups(obs: list[PriceObservation], ix: AreaIndex, lo: date, hi: date) -> dict[GroupKey, Group]:
    groups: dict[GroupKey, Group] = {}
    for o in obs:
        grades = {o.grade or "any", "any"}
        for ptype, pstart in periods_of(o.observed_at):
            if pstart < lo or pstart > hi:
                continue
            for grade in grades:
                for akey, level in area_keys(o.admin_area_id, ix):
                    k = (o.country, o.crop_id, grade, akey, ptype, pstart)
                    g = groups.get(k) or groups.setdefault(k, Group(level, o.currency))
                    vals, _ = g.refs[o.source].get(o.source_ref_id, ([], o.buyer_id))
                    vals.append(float(o.price_per_kg))
                    g.refs[o.source][o.source_ref_id] = (vals, o.buyer_id)
    return groups


def stat_rows(k: GroupKey, g: Group, cfg: Config) -> list[dict]:
    country, crop, grade, akey, ptype, pstart = k
    rows: list[dict] = []
    combined: list[tuple[float, float]] = []
    combined_counts: dict[str, int] = {}
    combined_buyers: set = set()
    for source in ("offers", "deals", "market"):
        refs = g.refs.get(source) or {}
        if not refs:
            continue
        values = [(sum(v) / len(v), 1.0) for v, _ in refs.values()]
        buyers = {b for _, b in refs.values() if b is not None}
        published = source == "market" or len(buyers) >= cfg.price_min_buyers
        rows.append(dict(source=source, values=values, n_buyers=len(buyers), published=published,
                         source_counts={source: len(values)}))
        if published:
            w = cfg.price_deal_weight if source == "deals" else 1.0
            combined += [(v, w) for v, _ in values]
            combined_counts[source] = len(values)
            combined_buyers |= buyers
    if combined:
        rows.append(dict(source="combined", values=combined, n_buyers=len(combined_buyers), published=True,
                         source_counts=combined_counts))
    out = []
    for r in rows:
        s = summary(r["values"])
        out.append(dict(country=country, crop_id=crop, grade=grade, area_key=akey, area_level=g.area_level,
                        period_type=ptype, period_start=pstart, source=r["source"], currency=g.currency,
                        median=d4(s["median"]), p25=d4(s["p25"]), p75=d4(s["p75"]), min=d4(s["min"]),
                        max=d4(s["max"]), n_obs=len(r["values"]), n_buyers=r["n_buyers"],
                        source_counts=r["source_counts"], published=r["published"]))
    return out


async def run(session: AsyncSession, start: date, end: date, cfg: Config, ix: AreaIndex) -> dict:
    lo, hi = range_bounds(start, end)
    rebuilt = {}
    for src in REBUILT:
        rebuilt[src.name] = await src.rebuild(session, lo, hi)
    obs = (await session.execute(select(PriceObservation).where(
        PriceObservation.observed_at >= lo, PriceObservation.observed_at <= hi))).scalars().all()
    groups = build_groups(list(obs), ix, lo, hi)
    await session.execute(delete(PriceStat).where(PriceStat.period_start >= lo, PriceStat.period_start <= hi))
    now = utcnow()
    new: dict[tuple, PriceStat] = {}
    for k in sorted(groups, key=lambda k: k[5]):  # oldest first: the previous period is known when needed
        for row in stat_rows(k, groups[k], cfg):
            st = PriceStat(computed_at=now, **row)
            new[(st.country, st.crop_id, st.grade, st.area_key, st.period_type, st.period_start, st.source)] = st
    for key, st in new.items():
        prev_key = (*key[:5], previous_period(st.period_type, st.period_start), key[6])
        prev = new.get(prev_key)
        if prev is None:
            prev = (await session.execute(select(PriceStat).where(and_(
                PriceStat.country == key[0], PriceStat.crop_id == key[1], PriceStat.grade == key[2],
                PriceStat.area_key == key[3], PriceStat.period_type == key[4], PriceStat.period_start == prev_key[5],
                PriceStat.source == key[6])))).scalar_one_or_none()
        if prev is not None and prev.median:
            st.change_pct = Decimal(str(round((float(st.median) - float(prev.median)) / float(prev.median) * 100, 2)))
        session.add(st)
    await session.flush()
    return {"observations": len(obs), "rebuilt": rebuilt, "stats": len(new), "from": lo.isoformat(),
            "to": hi.isoformat()}
