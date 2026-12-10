"""Pure helpers: units → kg, weighted percentiles, periods."""
from __future__ import annotations

import re
from datetime import date, timedelta
from decimal import Decimal

FIXED_KG = {"kg": 1, "kgs": 1, "kilogram": 1, "kilograms": 1, "g": 0.001, "gram": 0.001, "grams": 0.001,
            "tonne": 1000, "tonnes": 1000, "t": 1000, "ton": 1000, "tons": 1000, "mt": 1000,
            "quintal": 100, "quintals": 100, "q": 100, "qtl": 100}
_PACK = re.compile(r"^(bag|crate|sack|box)s?[\s_-]*(?:of[\s_-]*)?(\d+(?:\.\d+)?)[\s_-]*kg$|"
                   r"^(\d+(?:\.\d+)?)[\s_-]*kg[\s_-]*(bag|crate|sack|box)s?$")


def kg_per_unit(unit: str | None) -> float | None:
    """'kg' → 1, 'tonne' → 1000, 'quintal' → 100, 'bag_90kg' / '90 kg bag' / 'crate of 12kg' → 90 / 12; else None."""
    u = (unit or "").strip().lower()
    if u in FIXED_KG:
        return float(FIXED_KG[u])
    m = _PACK.match(u)
    if m:
        return float(m.group(2) or m.group(3))
    return None


def weighted_quantile(values: list[tuple[float, float]], q: float) -> float:
    """values: (value, weight). Midpoint (Hazen) positions, linear interpolation; with equal weights the median
    is the usual median."""
    pts = sorted(values)
    total = sum(w for _, w in pts)
    cum, pos = 0.0, []
    for v, w in pts:
        pos.append(((cum + w / 2) / total, v))
        cum += w
    if q <= pos[0][0]:
        return pos[0][1]
    if q >= pos[-1][0]:
        return pos[-1][1]
    for (p0, v0), (p1, v1) in zip(pos, pos[1:]):
        if p0 <= q <= p1:
            return v0 if p1 == p0 else v0 + (v1 - v0) * (q - p0) / (p1 - p0)
    return pos[-1][1]


def summary(values: list[tuple[float, float]]) -> dict:
    return {"median": weighted_quantile(values, 0.5), "p25": weighted_quantile(values, 0.25),
            "p75": weighted_quantile(values, 0.75), "min": min(v for v, _ in values),
            "max": max(v for v, _ in values)}


def week_start(d: date) -> date:
    return d - timedelta(days=d.weekday())


def month_start(d: date) -> date:
    return d.replace(day=1)


def previous_period(period_type: str, start: date) -> date:
    if period_type == "week":
        return start - timedelta(days=7)
    return (start - timedelta(days=1)).replace(day=1)


def d4(v: float) -> Decimal:
    return Decimal(str(round(v, 4)))
