"""Matching and price settings: defaults here, overrides in `matching_config` (edited by admins, audited in
`config_changes`). Read with `load(session)`; nothing reads the table directly."""
from __future__ import annotations

from dataclasses import dataclass, fields

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.matching.models import ConfigChange, MatchingConfig


@dataclass(frozen=True)
class Config:
    weight_location: float = 40
    weight_timing: float = 25
    weight_quantity: float = 20
    weight_variety: float = 10
    weight_grade: float = 5
    threshold: int = 50  # pairs scoring below are not stored (an open match falling below is invalidated)
    timing_tolerance_days: int = 21
    distance_limit_km: float = 50  # "nearby" when the farm is this close to a sourcing area's centre
    auto_approve_enabled: bool = False
    auto_approve_min_score: int = 80
    farmer_daily_limit: int = 1  # match messages per farmer per 24 hours
    price_min_buyers: int = 3  # buyer-offer figures need this many distinct buyers to be shown
    price_deal_weight: float = 2.0  # deals count this many times an offer / market price in the combined figure

    @property
    def weights(self) -> dict[str, float]:
        return {"location": self.weight_location, "timing": self.weight_timing, "quantity": self.weight_quantity,
                "variety": self.weight_variety, "grade": self.weight_grade}


DEFAULTS = Config()
KEYS = {f.name: f.type for f in fields(Config)}
LIMITS: dict[str, tuple[float, float]] = {
    "weight_location": (0, 100), "weight_timing": (0, 100), "weight_quantity": (0, 100), "weight_variety": (0, 100),
    "weight_grade": (0, 100), "threshold": (0, 100), "timing_tolerance_days": (0, 120), "distance_limit_km": (0, 500),
    "auto_approve_min_score": (0, 100), "farmer_daily_limit": (1, 10), "price_min_buyers": (1, 50),
    "price_deal_weight": (1, 10),
}
LABELS = {
    "weight_location": "Weight: location", "weight_timing": "Weight: timing", "weight_quantity": "Weight: quantity",
    "weight_variety": "Weight: variety", "weight_grade": "Weight: grade", "threshold": "Match threshold (score)",
    "timing_tolerance_days": "Timing tolerance (days)", "distance_limit_km": "Nearby distance (km)",
    "auto_approve_enabled": "Auto-approve matches", "auto_approve_min_score": "Auto-approve from score",
    "farmer_daily_limit": "Match messages per farmer per day", "price_min_buyers": "Minimum buyers to publish offers",
    "price_deal_weight": "Weight of deal prices",
}


class ConfigError(ValueError):
    def __init__(self, key: str, message: str):
        super().__init__(message)
        self.key = key


def _coerce(key: str, value):
    t = KEYS[key]
    if t in ("bool", bool):
        if not isinstance(value, bool):
            raise ConfigError(key, f"{LABELS[key]} must be true or false.")
        return value
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ConfigError(key, f"{LABELS[key]} must be a number.")
    lo, hi = LIMITS[key]
    if not lo <= value <= hi:
        raise ConfigError(key, f"{LABELS[key]} must be between {lo:g} and {hi:g}.")
    return int(value) if t in ("int", int) else float(value)


async def load(session: AsyncSession) -> Config:
    rows = (await session.execute(select(MatchingConfig))).scalars().all()
    over = {r.key: r.value for r in rows if r.key in KEYS}
    return Config(**{**DEFAULTS.__dict__, **over})


async def update(session: AsyncSession, changes: dict, actor_id) -> Config:
    unknown = [k for k in changes if k not in KEYS]
    if unknown:
        raise ConfigError(unknown[0], f"Unknown setting: {unknown[0]}")
    clean = {k: _coerce(k, v) for k, v in changes.items()}
    current = await load(session)
    merged = Config(**{**current.__dict__, **clean})
    if sum(merged.weights.values()) <= 0:
        raise ConfigError("weight_location", "At least one weight must be more than 0.")
    for k, v in clean.items():
        old = getattr(current, k)
        if old == v:
            continue
        row = await session.get(MatchingConfig, k)
        if row is None:
            session.add(MatchingConfig(key=k, value=v, updated_by=actor_id))
        else:
            row.value, row.updated_by = v, actor_id
        session.add(ConfigChange(key=k, old_value=old, new_value=v, changed_by=actor_id))
    await session.flush()
    return merged


def as_rows(cfg: Config) -> list[dict]:
    return [{"key": k, "label": LABELS[k], "value": getattr(cfg, k), "default": getattr(DEFAULTS, k),
             "min": LIMITS.get(k, (None, None))[0], "max": LIMITS.get(k, (None, None))[1],
             "type": "bool" if KEYS[k] in ("bool", bool) else "number"} for k in KEYS]
