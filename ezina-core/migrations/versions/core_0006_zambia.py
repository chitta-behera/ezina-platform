"""Zambia, the pilot country: countries.sort_order, the countries from ezina_domain/config/countries.yaml (ZM first),
and Zambia's 10 provinces and 116 districts in admin_areas (from app/geo/data/admin_areas.csv).

Area source: OCHA COD-AB "Zambia - Subnational Administrative Boundaries" (source: Disaster Management and Mitigation
Unit, Zambia; reviewed 30 Oct 2025), names and representative points; province ids are ISO 3166-2:ZM codes.

Inspector-guarded and safe to re-run: inserts what is missing, updates country facts, never touches `active`.
The downgrade removes the Zambian areas only while nothing refers to them, then the column; the ZM country row is
removed only while no buyer or buying request uses it.
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from app.geo.resolve import load_csv
from ezina_domain import countries as C

revision = "core_0006"
down_revision = "core_0005"
branch_labels = None
depends_on = None

AREA_REFS = [("buying_request_locations", "admin_area_id"), ("price_observations", "admin_area_id"),
             ("matches", "farm_area_id")]


def _columns(insp, table: str) -> set[str]:
    return {c["name"] for c in insp.get_columns(table)}


def _sync_countries(bind) -> None:
    have = {r[0] for r in bind.execute(sa.text("SELECT code FROM countries"))}
    for c in C.all_countries():
        values = {"code": c.code, "name": c.name, "currency": c.currency.code, "symbol": c.currency.symbol,
                  "tz": c.timezone, "sort": c.sort_order}
        if c.code in have:
            bind.execute(sa.text("UPDATE countries SET name = :name, currency = :currency, currency_symbol = :symbol, "
                                 "timezone = :tz, sort_order = :sort WHERE code = :code"), values)
        else:
            bind.execute(sa.text("INSERT INTO countries (code, name, currency, currency_symbol, timezone, active, "
                                 "sort_order) VALUES (:code, :name, :currency, :symbol, :tz, :active, :sort)"),
                         {**values, "active": True})


def _seed_areas(bind, country: str) -> None:
    have = {r[0] for r in bind.execute(sa.text("SELECT id FROM admin_areas"))}
    rows = [a for a in load_csv() if a.country == country and a.id not in have]
    t = sa.table("admin_areas", sa.column("id"), sa.column("country"), sa.column("level"), sa.column("kind"),
                 sa.column("parent_id"), sa.column("name"), sa.column("aliases", sa.JSON()), sa.column("lat"),
                 sa.column("lng"), sa.column("active"))
    for level in (1, 2):  # parents first
        batch = [dict(id=a.id, country=a.country, level=a.level, kind=a.kind, parent_id=a.parent_id, name=a.name,
                      aliases=list(a.aliases), lat=a.lat, lng=a.lng, active=True) for a in rows if a.level == level]
        if batch:
            op.bulk_insert(t, batch)


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if "sort_order" not in _columns(insp, "countries"):
        with op.batch_alter_table("countries") as b:
            b.add_column(sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"))
    _sync_countries(bind)
    _seed_areas(bind, "ZM")


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    used = 0
    for table, col in AREA_REFS:
        if insp.has_table(table) and col in _columns(insp, table):
            used += bind.execute(sa.text(f"SELECT count(*) FROM {table} WHERE {col} LIKE 'ZM-%'")).scalar() or 0
    if used:
        raise RuntimeError("Zambian areas are in use; downgrade refused, nothing was changed")
    bind.execute(sa.text("DELETE FROM admin_areas WHERE country = 'ZM' AND level = 2"))
    bind.execute(sa.text("DELETE FROM admin_areas WHERE country = 'ZM'"))
    in_use = sum(bind.execute(sa.text(f"SELECT count(*) FROM {t} WHERE country = 'ZM'")).scalar() or 0
                 for t in ("buyers", "buying_requests") if insp.has_table(t))
    if not in_use:
        bind.execute(sa.text("DELETE FROM countries WHERE code = 'ZM'"))
    if "sort_order" in _columns(insp, "countries"):
        with op.batch_alter_table("countries") as b:
            b.drop_column("sort_order")
