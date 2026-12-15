"""Keeps the `countries` table in step with ezina_domain/config/countries.yaml (the single source of country facts).

Runs at every ezina-core start and in migration core_0006: inserts missing countries and updates name, currency,
symbol, time zone and display order; never touches `active` (switched in the database)."""
from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.buying.models import Country
from ezina_domain import countries as C

log = logging.getLogger("ezina.core.countries")


def rows() -> list[dict]:
    return [{"code": c.code, "name": c.name, "currency": c.currency.code, "currency_symbol": c.currency.symbol,
             "timezone": c.timezone, "sort_order": c.sort_order} for c in C.all_countries()]


async def sync(session: AsyncSession) -> int:
    """Brings the table in line with the file; returns how many rows were added or changed."""
    have = {c.code: c for c in (await session.execute(select(Country))).scalars()}
    changed = 0
    for r in rows():
        row = have.get(r["code"])
        if row is None:
            session.add(Country(**r, active=True))
            changed += 1
        elif any(getattr(row, k) != v for k, v in r.items()):
            for k, v in r.items():
                setattr(row, k, v)
            changed += 1
    if changed:
        log.info("countries table updated from countries.yaml", extra={"changed": changed})
    return changed
