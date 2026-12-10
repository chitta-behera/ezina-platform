"""ezina-core: users, sessions, email tokens, buyers, buyer documents, buyer review log

Revision ID: core_0001
Revises:
Create Date: 2026-12-08

New tables only, in the database shared with ezina-connect (none of its tables is touched). Each table is created
only if it does not exist yet.
"""
import sqlalchemy as sa
from alembic import op

revision = "core_0001"
down_revision = None
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)
ROLES = "('admin','operation','buyer')"
PURPOSES = "('verify_email','invite','reset_password')"
STATUSES = ("('profile','business','submitted','verification_pending','needs_information','verified','rejected',"
            "'suspended')")
TYPES = "('individual_trader','processor','wholesaler','retailer','exporter','institution','other')"
KINDS = "('registration_certificate','identity_evidence')"


def _has(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def upgrade() -> None:
    if not _has("users"):
        op.create_table(
            "users",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("email", sa.String(320), nullable=False),
            sa.Column("first_name", sa.String(100), nullable=False),
            sa.Column("last_name", sa.String(100), nullable=False),
            sa.Column("role", sa.String(20), nullable=False),
            sa.Column("password_hash", sa.String(255)),
            sa.Column("google_sub", sa.String(255), unique=True),
            sa.Column("email_verified_at", TS),
            sa.Column("terms_version", sa.String(20)),
            sa.Column("terms_accepted_at", TS),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("created_by", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")),
            sa.Column("last_login_at", TS),
            sa.Column("failed_logins", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("locked_until", TS),
            sa.Column("created_at", TS, nullable=False, server_default=sa.func.now()),
            sa.Column("updated_at", TS, nullable=False, server_default=sa.func.now()),
            sa.CheckConstraint(f"role IN {ROLES}", name="ck_users_role"),
        )
        op.create_index("ix_users_email", "users", ["email"], unique=True)
        op.create_index("ix_users_role", "users", ["role"])
    if not _has("user_sessions"):
        op.create_table(
            "user_sessions",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
            sa.Column("created_at", TS, nullable=False),
            sa.Column("expires_at", TS, nullable=False),
            sa.Column("last_seen_at", TS, nullable=False),
            sa.Column("revoked_at", TS),
            sa.Column("user_agent", sa.String(300)),
        )
        op.create_index("ix_user_sessions_user_id", "user_sessions", ["user_id"])
    if not _has("auth_tokens"):
        op.create_table(
            "auth_tokens",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("purpose", sa.String(20), nullable=False),
            sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
            sa.Column("created_at", TS, nullable=False),
            sa.Column("expires_at", TS, nullable=False),
            sa.Column("used_at", TS),
            sa.CheckConstraint(f"purpose IN {PURPOSES}", name="ck_auth_tokens_purpose"),
        )
        op.create_index("ix_auth_tokens_user_id", "auth_tokens", ["user_id"])
    if not _has("buyers"):
        op.create_table(
            "buyers",
            sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
            sa.Column("status", sa.String(30), nullable=False),
            sa.Column("phone", sa.String(20)),
            sa.Column("phone_verified_at", TS),
            sa.Column("buyer_type", sa.String(30)),
            sa.Column("buyer_type_other", sa.String(200)),
            sa.Column("company_name", sa.String(200)),
            sa.Column("registration_number", sa.String(100)),
            sa.Column("legal_name", sa.String(200)),
            sa.Column("tax_id", sa.String(100)),
            sa.Column("business_address", sa.Text()),
            sa.Column("website", sa.String(300)),
            sa.Column("years_in_operation", sa.Integer()),
            sa.Column("contact_person", sa.String(200)),
            sa.Column("contact_designation", sa.String(200)),
            sa.Column("submitted_at", TS),
            sa.Column("status_note", sa.Text()),
            sa.Column("reviewed_by", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")),
            sa.Column("reviewed_at", TS),
            sa.Column("created_at", TS, nullable=False, server_default=sa.func.now()),
            sa.Column("updated_at", TS, nullable=False, server_default=sa.func.now()),
            sa.CheckConstraint(f"status IN {STATUSES}", name="ck_buyers_status"),
            sa.CheckConstraint(f"buyer_type IS NULL OR buyer_type IN {TYPES}", name="ck_buyers_buyer_type"),
            sa.CheckConstraint("years_in_operation IS NULL OR years_in_operation >= 0", name="ck_buyers_years"),
        )
        op.create_index("ix_buyers_status", "buyers", ["status"])
    if not _has("buyer_documents"):
        op.create_table(
            "buyer_documents",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("buyer_id", sa.Uuid(), sa.ForeignKey("buyers.user_id", ondelete="CASCADE"), nullable=False),
            sa.Column("kind", sa.String(30), nullable=False),
            sa.Column("storage_key", sa.String(300), nullable=False),
            sa.Column("mime_type", sa.String(50), nullable=False),
            sa.Column("size", sa.Integer(), nullable=False),
            sa.Column("sha256", sa.String(64), nullable=False),
            sa.Column("original_name", sa.String(200)),
            sa.Column("created_at", TS, nullable=False),
            sa.Column("deleted_at", TS),
            sa.CheckConstraint(f"kind IN {KINDS}", name="ck_buyer_documents_kind"),
        )
        op.create_index("ix_buyer_documents_buyer_id", "buyer_documents", ["buyer_id"])
    if not _has("buyer_review_actions"):
        op.create_table(
            "buyer_review_actions",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("buyer_id", sa.Uuid(), sa.ForeignKey("buyers.user_id", ondelete="CASCADE"), nullable=False),
            sa.Column("from_status", sa.String(30)),
            sa.Column("to_status", sa.String(30), nullable=False),
            sa.Column("note", sa.Text()),
            sa.Column("actor_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")),
            sa.Column("created_at", TS, nullable=False),
        )
        op.create_index("ix_buyer_review_actions_buyer", "buyer_review_actions", ["buyer_id", "created_at"])


def downgrade() -> None:
    for t in ("buyer_review_actions", "buyer_documents", "buyers", "auth_tokens",
              "user_sessions", "users"):
        if _has(t):
            op.drop_table(t)
