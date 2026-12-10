"""Farmer address instead of county / sub-county / village; country from the phone number

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-07

farmers: state, district, village -> address_text, address_lat, address_lng (typed address or a WhatsApp location
pin). country becomes nullable without a default: it is derived from the WhatsApp number (+254 -> KE).

NO DATA IS MIGRATED OR DELETED. If any farmer still has a value in state / district / village (the downgrade:
address_* or a missing country), the revision stops, changing nothing; delete those (test) rows first.

0001 builds the baseline with create_all from the current models, so every step checks first and does only what is
missing.
"""
import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

OLD = ("state", "district", "village")
NEW = ("address_text", "address_lat", "address_lng")


def _cols() -> set[str]:
    insp = sa.inspect(op.get_bind())
    return {c["name"] for c in insp.get_columns("farmers")} if insp.has_table("farmers") else set()


def _refuse_if(condition: str, what: str) -> None:
    n = op.get_bind().execute(sa.text(f"SELECT COUNT(*) FROM farmers WHERE {condition}")).scalar()
    if n:
        raise RuntimeError(
            f"Migration 0008 would lose data: {n} farmer row(s) have {what}. It does not migrate data. "
            "Delete those (test) rows first, then run the migration again. Nothing was changed."
        )


def upgrade() -> None:
    cols = _cols()
    if not cols:
        return
    present_old = [c for c in OLD if c in cols]
    if present_old:
        _refuse_if(" OR ".join(f"{c} IS NOT NULL" for c in present_old), "a county / sub-county / village")
    with op.batch_alter_table("farmers") as b:
        for c in present_old:
            b.drop_column(c)
        if "address_text" not in cols:
            b.add_column(sa.Column("address_text", sa.String(300)))
        if "address_lat" not in cols:
            b.add_column(sa.Column("address_lat", sa.Float()))
        if "address_lng" not in cols:
            b.add_column(sa.Column("address_lng", sa.Float()))
        b.alter_column("country", existing_type=sa.String(2), nullable=True, server_default=None)


def downgrade() -> None:
    cols = _cols()
    if not cols:
        return
    present_new = [c for c in NEW if c in cols]
    _refuse_if(" OR ".join([f"{c} IS NOT NULL" for c in present_new] + ["country IS NULL"]),
               "an address or no country")
    with op.batch_alter_table("farmers") as b:
        for c in present_new:
            b.drop_column(c)
        if "state" not in cols:
            b.add_column(sa.Column("state", sa.String(100)))
        if "district" not in cols:
            b.add_column(sa.Column("district", sa.String(100)))
        if "village" not in cols:
            b.add_column(sa.Column("village", sa.String(200)))
        b.alter_column("country", existing_type=sa.String(2), nullable=False, server_default="KE")
