"""identity_documents.name_match_detail: how the ID name check reached its result (which layer decided, the farmer's
name tokens found in the OCR text, both layers' scores, the OCR line count). Never OCR text or an ID number.

Inspector-guarded: adds the column only when it is missing; safe on a database with rows.
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "core_0007"
down_revision = "core_0006"
branch_labels = None
depends_on = None


def _has(table: str, column: str) -> bool:
    insp = sa.inspect(op.get_bind())
    return table in insp.get_table_names() and column in {c["name"] for c in insp.get_columns(table)}


def upgrade() -> None:
    if not _has("identity_documents", "name_match_detail"):
        op.add_column("identity_documents", sa.Column("name_match_detail", sa.JSON().with_variant(postgresql.JSONB(), "postgresql"), nullable=True))


def downgrade() -> None:
    if _has("identity_documents", "name_match_detail"):
        op.drop_column("identity_documents", "name_match_detail")
