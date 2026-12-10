"""review_notifications (outbox of WhatsApp notifications for Ops review decisions); merges the two histories

Revision ID: core_0002
Revises: core_0001, 0008
Create Date: 2026-12-09

From here on there is one history for the whole shared database, owned by ezina-core: the farmer / crop / WhatsApp
tables (revisions 0001-0008, formerly ezina-connect/migrations) and the accounts / buyers tables (core_0001) meet in
this revision. Inspector-guarded: on a fresh database 0001 already created the table from the current models.
"""
import sqlalchemy as sa
from alembic import op

revision = "core_0002"
down_revision = ("core_0001", "0008")
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if insp.has_table("review_notifications"):
        return
    json = sa.JSON().with_variant(sa.dialects.postgresql.JSONB(), "postgresql")
    op.create_table(
        "review_notifications",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("review_action_id", sa.Uuid(), sa.ForeignKey("review_actions.id", ondelete="SET NULL"), unique=True),
        sa.Column("entity_type", sa.String(10), nullable=False),
        sa.Column("entity_id", sa.Uuid(), nullable=False),
        sa.Column("action", sa.String(20), nullable=False),
        sa.Column("note", sa.Text()),
        sa.Column("requested_fields", json),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("next_attempt_at", TS, nullable=False),
        sa.Column("last_error", sa.Text()),
        sa.Column("result", sa.String(60)),
        sa.Column("message_id", sa.Uuid()),
        sa.Column("sent_at", TS),
        sa.Column("created_at", TS, nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", TS, nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("entity_type IN ('farmer','crop')", name="ck_review_notifications_entity_type"),
        sa.CheckConstraint("action IN ('approve','reject','request_info')", name="ck_review_notifications_action"),
        sa.CheckConstraint("status IN ('pending','sent','skipped','failed')", name="ck_review_notifications_status"),
    )
    op.create_index("ix_review_notifications_due", "review_notifications", ["status", "next_attempt_at"])
    op.create_index("ix_review_notifications_entity", "review_notifications", ["entity_type", "entity_id"])


def downgrade() -> None:
    if sa.inspect(op.get_bind()).has_table("review_notifications"):
        op.drop_table("review_notifications")
