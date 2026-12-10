"""Reading the published price statistics (buyers, farmers later, the match detail). Never returns an unpublished
figure or an individual buyer's offer."""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.buying.views import money
from app.database import utcnow
from app.geo.resolve import AreaIndex
from app.prices.models import PriceStat
from app.prices.stats import month_start

LOOKBACK_MONTHS = 3
NOT_ENOUGH = "Not enough data"


def _num(v) -> float | None:
    return float(v) if v is not None else None


def stat_row(s: PriceStat, symbol: str = "", area_name: str | None = None) -> dict:
    return {"country": s.country, "crop_id": s.crop_id, "grade": s.grade, "area_key": s.area_key,
            "area_name": area_name, "area_level": s.area_level, "period_type": s.period_type,
            "period_start": s.period_start.isoformat(), "source": s.source, "currency": s.currency,
            "median": _num(s.median), "p25": _num(s.p25), "p75": _num(s.p75), "min": _num(s.min), "max": _num(s.max),
            "n_obs": s.n_obs, "n_buyers": s.n_buyers, "source_counts": s.source_counts or {},
            "change_pct": _num(s.change_pct), "published": s.published,
            "median_text": f"{money(symbol, s.median)}/kg" if symbol else None}


async def insight(session: AsyncSession, country: str, crop_id: str, area_id: str | None, grade: str | None,
                  ix: AreaIndex, symbol: str = "", crop_name: str | None = None) -> dict:
    """The latest published monthly figure for the most specific area that has one (area → parent → country)."""
    a = ix.get(area_id)
    keys: list[tuple[str, str | None]] = []
    while a is not None:
        keys.append((a.id, a.name))
        a = ix.parent(a)
    keys.append(("*", None))
    since = month_start(utcnow().date() - timedelta(days=31 * LOOKBACK_MONTHS))
    for g in dict.fromkeys([grade or "any", "any"]):
        for key, name in keys:
            rows = (await session.execute(select(PriceStat).where(
                PriceStat.country == country, PriceStat.crop_id == crop_id, PriceStat.grade == g,
                PriceStat.area_key == key, PriceStat.period_type == "month", PriceStat.period_start >= since,
                PriceStat.published.is_(True)).order_by(PriceStat.period_start.desc()))).scalars().all()
            pick = next((r for r in rows if r.source == "combined"), None)
            if pick is None:
                continue
            offers = next((r for r in rows if r.source == "offers" and r.period_start == pick.period_start), None)
            market = next((r for r in rows if r.source == "market" and r.period_start == pick.period_start), None)
            where = name or "your country"
            parts = []
            if offers is not None:
                parts.append(f"from {offers.n_buyers} buyers")
            if market is not None:
                parts.append(f"{market.n_obs} market prices")
            text = (f"Recent prices for {crop_name or crop_id} in {where}: median {money(symbol, pick.median)}/kg"
                    + (f" ({', '.join(parts)})" if parts else ""))
            return {"available": True, "text": text, "grade": g, "area_name": name,
                    **stat_row(pick, symbol, name),
                    "offers": stat_row(offers, symbol, name) if offers else None,
                    "market": stat_row(market, symbol, name) if market else None}
    return {"available": False, "text": NOT_ENOUGH, "message": NOT_ENOUGH}


def compare(price_lo: float | None, price_hi: float | None, median: float | None) -> dict | None:
    """The buyer's per-kg offer against a median: % above (+) / below (−) at the midpoint."""
    if price_lo is None or price_hi is None or not median:
        return None
    mid = (price_lo + price_hi) / 2
    return {"offer_mid_per_kg": round(mid, 4), "median_per_kg": median,
            "difference_pct": round((mid - median) / median * 100, 1)}
