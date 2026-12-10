"""buying requests: countries, grades, buying_requests (+ locations, history), notification_events; buyers.country;
review_actions accepts entity_type 'buying_request'

Revision ID: core_0003
Revises: core_0002
Create Date: 2026-12-09

Inspector-guarded and safe on a database with rows. buyers.country is filled from each buyer's phone number
(calling code). Seeds: countries KE / IN / BW (currency, time zone) and grades Any / A / B / C / Other.
The downgrade refuses, changing nothing, while any buying request exists.
"""
import sqlalchemy as sa
from alembic import op

from ezina_domain.phone_country import country_from_phone

revision = "core_0003"
down_revision = "core_0002"
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)
COUNTRIES = [
    {"code": "KE", "name": "Kenya", "currency": "KES", "currency_symbol": "KSh", "timezone": "Africa/Nairobi", "active": True},
    {"code": "IN", "name": "India", "currency": "INR", "currency_symbol": "₹", "timezone": "Asia/Kolkata", "active": True},
    {"code": "BW", "name": "Botswana", "currency": "BWP", "currency_symbol": "P", "timezone": "Africa/Gaborone", "active": True},
]
GRADES = [
    {"code": "any", "label": "Any", "requires_text": False, "sort_order": 0, "active": True},
    {"code": "grade_a", "label": "Grade A", "requires_text": False, "sort_order": 1, "active": True},
    {"code": "grade_b", "label": "Grade B", "requires_text": False, "sort_order": 2, "active": True},
    {"code": "grade_c", "label": "Grade C", "requires_text": False, "sort_order": 3, "active": True},
    {"code": "other", "label": "Other", "requires_text": True, "sort_order": 9, "active": True},
]
STATUSES = "('draft','pending_review','needs_info','active','paused','rejected','cancelled','expired')"
UNITS = "('kg','tonne','bag','crate')"
NEW_TABLES = ["notification_events", "buying_request_history", "buying_request_locations", "buying_requests",
              "grades", "countries"]


def _json():
    return sa.JSON().with_variant(sa.dialects.postgresql.JSONB(), "postgresql")


def _seed(table: str, key: str, rows: list[dict]) -> None:
    bind = op.get_bind()
    have = {r[0] for r in bind.execute(sa.text(f"SELECT {key} FROM {table}"))}
    cols = list(rows[0])
    t = sa.table(table, *(sa.column(c) for c in cols))
    missing = [r for r in rows if r[key] not in have]
    if missing:
        op.bulk_insert(t, missing)


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)

    if not insp.has_table("countries"):
        op.create_table(
            "countries",
            sa.Column("code", sa.String(2), primary_key=True),
            sa.Column("name", sa.String(100), nullable=False),
            sa.Column("currency", sa.String(3), nullable=False),
            sa.Column("currency_symbol", sa.String(8), nullable=False),
            sa.Column("timezone", sa.String(64), nullable=False),
            sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        )
    _seed("countries", "code", COUNTRIES)

    if not insp.has_table("grades"):
        op.create_table(
            "grades",
            sa.Column("code", sa.String(30), primary_key=True),
            sa.Column("label", sa.String(100), nullable=False),
            sa.Column("description", sa.Text()),
            sa.Column("crop_id", sa.String(50), sa.ForeignKey("crops.id", ondelete="CASCADE")),
            sa.Column("requires_text", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        )
    _seed("grades", "code", GRADES)

    # buyers.country, from the phone's calling code
    if "country" not in {c["name"] for c in insp.get_columns("buyers")}:
        with op.batch_alter_table("buyers") as b:
            b.add_column(sa.Column("country", sa.String(2)))
    for user_id, phone in bind.execute(sa.text("SELECT user_id, phone FROM buyers WHERE country IS NULL AND phone IS NOT NULL")).all():
        code = country_from_phone(phone)
        if code:
            bind.execute(sa.text("UPDATE buyers SET country = :c WHERE user_id = :u"), {"c": code, "u": user_id})

    if not insp.has_table("buying_requests"):
        op.create_table(
            "buying_requests",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("buyer_id", sa.Uuid(), sa.ForeignKey("buyers.user_id", ondelete="CASCADE"), nullable=False),
            sa.Column("country", sa.String(2), nullable=False),
            sa.Column("crop_id", sa.String(50), sa.ForeignKey("crops.id"), nullable=False),
            sa.Column("variety_id", sa.String(80), sa.ForeignKey("crop_varieties.id", ondelete="SET NULL")),
            sa.Column("variety_any", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("variety_other_text", sa.String(200)),
            sa.Column("grade_code", sa.String(30), sa.ForeignKey("grades.code")),
            sa.Column("grade_other_text", sa.String(200)),
            sa.Column("quality_spec_text", sa.Text()),
            sa.Column("qty_min", sa.Numeric(16, 3)),
            sa.Column("qty_max", sa.Numeric(16, 3)),
            sa.Column("qty_unit", sa.String(10)),
            sa.Column("kg_per_pack", sa.Numeric(10, 3)),
            sa.Column("min_qty_kg", sa.Numeric(16, 3)),
            sa.Column("max_qty_kg", sa.Numeric(16, 3)),
            sa.Column("currency", sa.String(3), nullable=False),
            sa.Column("price_min", sa.Numeric(14, 2)),
            sa.Column("price_max", sa.Numeric(14, 2)),
            sa.Column("price_unit", sa.String(10)),
            sa.Column("price_min_per_kg", sa.Numeric(16, 4)),
            sa.Column("price_max_per_kg", sa.Numeric(16, 4)),
            sa.Column("frequency", sa.String(10)),
            sa.Column("delivery_date_from", sa.Date()),
            sa.Column("delivery_date_to", sa.Date()),
            sa.Column("start_date", sa.Date()),
            sa.Column("end_date", sa.Date()),
            sa.Column("preferred_delivery_day", sa.Integer()),
            sa.Column("fulfilment_mode", sa.String(20)),
            sa.Column("delivery_address", sa.Text()),
            sa.Column("collection_notes", sa.Text()),
            sa.Column("packaging_text", sa.String(200)),
            sa.Column("payment_terms", sa.String(20)),
            sa.Column("payment_terms_other", sa.String(200)),
            sa.Column("payment_methods", _json(), nullable=False),
            sa.Column("status", sa.String(20), nullable=False),
            sa.Column("expires_at", TS),
            sa.Column("expiry_warned_at", TS),
            sa.Column("renewed_from_id", sa.Uuid(), sa.ForeignKey("buying_requests.id", ondelete="SET NULL")),
            sa.Column("cancel_reason", sa.Text()),
            sa.Column("cancelled_at", TS),
            sa.Column("review_note", sa.Text()),
            sa.Column("reviewed_by", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")),
            sa.Column("reviewed_at", TS),
            sa.Column("submitted_at", TS),
            sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("created_at", TS, nullable=False, server_default=sa.func.now()),
            sa.Column("updated_at", TS, nullable=False, server_default=sa.func.now()),
            sa.CheckConstraint(f"status IN {STATUSES}", name="ck_buying_requests_status"),
            sa.CheckConstraint("frequency IS NULL OR frequency IN ('one_time','weekly','monthly')",
                               name="ck_buying_requests_frequency"),
            sa.CheckConstraint(f"qty_unit IS NULL OR qty_unit IN {UNITS}", name="ck_buying_requests_qty_unit"),
            sa.CheckConstraint(f"price_unit IS NULL OR price_unit IN {UNITS}", name="ck_buying_requests_price_unit"),
            sa.CheckConstraint("fulfilment_mode IS NULL OR fulfilment_mode IN ('buyer_collects','farmer_delivers')",
                               name="ck_buying_requests_fulfilment"),
            sa.CheckConstraint("payment_terms IS NULL OR payment_terms IN ('on_delivery','within_3_days','within_7_days',"
                               "'within_14_days','within_30_days','other')", name="ck_buying_requests_payment_terms"),
            sa.CheckConstraint("qty_min IS NULL OR qty_min > 0", name="ck_buying_requests_qty_min"),
            sa.CheckConstraint("qty_min IS NULL OR qty_max IS NULL OR qty_max >= qty_min", name="ck_buying_requests_qty_range"),
            sa.CheckConstraint("price_min IS NULL OR price_min > 0", name="ck_buying_requests_price_min"),
            sa.CheckConstraint("price_min IS NULL OR price_max IS NULL OR price_max >= price_min",
                               name="ck_buying_requests_price_range"),
            sa.CheckConstraint("kg_per_pack IS NULL OR kg_per_pack > 0", name="ck_buying_requests_kg_per_pack"),
            sa.CheckConstraint("delivery_date_from IS NULL OR delivery_date_to IS NULL OR delivery_date_to >= delivery_date_from",
                               name="ck_buying_requests_delivery_window"),
            sa.CheckConstraint("start_date IS NULL OR end_date IS NULL OR end_date > start_date",
                               name="ck_buying_requests_recurring_dates"),
            sa.CheckConstraint("NOT (variety_any AND variety_id IS NOT NULL)", name="ck_buying_requests_variety"),
            sa.CheckConstraint("version >= 1", name="ck_buying_requests_version"),
        )
        op.create_index("ix_buying_requests_status_expiry", "buying_requests", ["status", "expires_at"])
        op.create_index("ix_buying_requests_buyer", "buying_requests", ["buyer_id", "status"])
        op.create_index("ix_buying_requests_crop_id", "buying_requests", ["crop_id"])

    if not insp.has_table("buying_request_locations"):
        op.create_table(
            "buying_request_locations",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("buying_request_id", sa.Uuid(), sa.ForeignKey("buying_requests.id", ondelete="CASCADE"), nullable=False),
            sa.Column("location_text", sa.String(120), nullable=False),
            sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        )
        op.create_index("ix_buying_request_locations_buying_request_id", "buying_request_locations", ["buying_request_id"])

    if not insp.has_table("buying_request_history"):
        op.create_table(
            "buying_request_history",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("buying_request_id", sa.Uuid(), sa.ForeignKey("buying_requests.id", ondelete="CASCADE"), nullable=False),
            sa.Column("version", sa.Integer(), nullable=False),
            sa.Column("change_type", sa.String(20), nullable=False),
            sa.Column("from_status", sa.String(20)),
            sa.Column("to_status", sa.String(20), nullable=False),
            sa.Column("data_json", _json(), nullable=False),
            sa.Column("changed_by", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")),
            sa.Column("actor", sa.String(10), nullable=False),
            sa.Column("note", sa.Text()),
            sa.Column("created_at", TS, nullable=False),
        )
        op.create_index("ix_buying_request_history_request", "buying_request_history", ["buying_request_id", "created_at"])

    if not insp.has_table("notification_events"):
        op.create_table(
            "notification_events",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("event_type", sa.String(60), nullable=False),
            sa.Column("entity_type", sa.String(30), nullable=False),
            sa.Column("entity_id", sa.Uuid(), nullable=False),
            sa.Column("recipient_user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("payload", _json(), nullable=False),
            sa.Column("dedupe_key", sa.String(120), unique=True),
            sa.Column("status", sa.String(10), nullable=False),
            sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("next_attempt_at", TS, nullable=False),
            sa.Column("last_error", sa.Text()),
            sa.Column("sent_at", TS),
            sa.Column("created_at", TS, nullable=False, server_default=sa.func.now()),
            sa.Column("updated_at", TS, nullable=False, server_default=sa.func.now()),
            sa.CheckConstraint("status IN ('pending','sent','skipped','failed')", name="ck_notification_events_status"),
        )
        op.create_index("ix_notification_events_due", "notification_events", ["status", "next_attempt_at"])
        op.create_index("ix_notification_events_entity", "notification_events", ["entity_type", "entity_id"])

    # review_actions: entity_type 'buying_request' (14 characters; the column was 10)
    _review_actions_entity(["farmer", "crop", "buying_request"], 20)


def _review_actions_entity(allowed: list[str], length: int) -> None:
    insp = sa.inspect(op.get_bind())
    col = next(c for c in insp.get_columns("review_actions") if c["name"] == "entity_type")
    checks = {c["name"]: c["sqltext"] for c in insp.get_check_constraints("review_actions")}
    current = checks.get("ck_review_actions_entity_type", "")
    wanted = all(f"'{a}'" in current for a in allowed) and not ("buying_request" in current and "buying_request" not in allowed)
    if getattr(col["type"], "length", None) == length and wanted:
        return
    with op.batch_alter_table("review_actions") as b:
        b.alter_column("entity_type", type_=sa.String(length), existing_type=col["type"], existing_nullable=False)
        if "ck_review_actions_entity_type" in checks:
            b.drop_constraint("ck_review_actions_entity_type", type_="check")
        b.create_check_constraint("ck_review_actions_entity_type",
                                  "entity_type IN (" + ",".join(f"'{a}'" for a in allowed) + ")")


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if insp.has_table("buying_requests") and bind.execute(sa.text("SELECT count(*) FROM buying_requests")).scalar():
        raise RuntimeError("buying_requests has rows; downgrade refused, nothing was changed")
    if bind.execute(sa.text("SELECT count(*) FROM review_actions WHERE entity_type = 'buying_request'")).scalar():
        raise RuntimeError("review_actions has buying_request rows; downgrade refused, nothing was changed")
    _review_actions_entity(["farmer", "crop"], 10)
    for t in NEW_TABLES:
        if insp.has_table(t):
            op.drop_table(t)
    if "country" in {c["name"] for c in insp.get_columns("buyers")}:
        with op.batch_alter_table("buyers") as b:
            b.drop_column("country")
