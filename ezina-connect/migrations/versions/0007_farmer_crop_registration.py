"""Split registration into Farmer Registration and Crop Registration

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-07

Existing tables are renamed and reshaped rather than recreated:

  farmers         kept: registration_status + verification_status -> one `status`; preferred_language -> language;
                  new profile, consent version, review and verification-summary columns
  conversations   -> conversation_sessions: keyed by phone (exists before any farmer record), farmer_id optional
  farmer_crops    -> crop_registrations: one row per crop a farmer registers (no more farm_id)
  farm_documents  -> media: owner_type / owner_id / purpose, soft delete
  verifications   -> review_actions: Ops decisions on farmers and crops
  farms, harvests dropped (crop_registrations carries the location, dates and quantities)
New: farmer_organizations, crops, crop_varieties, crop_registration_history.
Unchanged: identity_documents, messages.

NO DATA IS MIGRATED OR DELETED. The existing farmer data is test data that the owner clears by hand. Because this
revision drops and reshapes columns, it first checks that every affected table is empty and stops, changing nothing,
when any of them has rows (the message lists them). The downgrade has the same check.

0001 builds the baseline with create_all from the *current* models, so a database created from scratch already has
the new tables when it reaches this revision: every step checks first and does only what is missing.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

JSONType = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")
TS = sa.DateTime(timezone=True)

OLD_TABLES = ["farmers", "farms", "farmer_crops", "harvests", "farm_documents", "verifications", "conversations",
              "identity_documents"]
NEW_TABLES = ["farmers", "farmer_organizations", "crop_registrations", "crop_registration_history", "media",
              "review_actions", "conversation_sessions", "identity_documents"]

FARMER_CHECKS_NEW = {
    "ck_farmers_status": "status IN ('in_progress','pending_review','needs_info','approved','rejected')",
    "ck_farmers_farmer_type": "farmer_type IS NULL OR farmer_type IN ('individual','group','cooperative','commercial','other')",
}
FARMER_CHECKS_OLD = {
    "ck_farmers_registration_status": "registration_status IN ('NOT_STARTED','IN_PROGRESS','SUBMITTED','CANCELLED')",
    "ck_farmers_verification_status": "verification_status IN ('NOT_SUBMITTED','PENDING','VERIFIED','REJECTED','NEEDS_MORE_INFO')",
}
CROP_REG_CHECKS = {
    "ck_crop_registrations_status": "status IN ('draft','pending_review','needs_info','approved','rejected')",
    "ck_crop_registrations_area_unit": "area_unit IN ('acre','hectare')",
    "ck_crop_registrations_area_positive": "area_value > 0 AND area_hectares > 0",
    "ck_crop_registrations_variety_type": "variety_type IS NULL OR variety_type IN ('hybrid','improved','local')",
    "ck_crop_registrations_qty_unit": "expected_qty_unit IN ('kg','bag','tonne')",
    "ck_crop_registrations_kg_per_bag": "expected_qty_unit <> 'bag' OR kg_per_bag > 0",
    "ck_crop_registrations_qty_positive": "expected_qty_kg > 0 AND sale_qty_kg >= 0",
    "ck_crop_registrations_sale_le_expected": "sale_qty_kg <= expected_qty_kg",
    "ck_crop_registrations_harvest_after_planting": "expected_harvest_month >= planting_month",
}


# ------------------------------------------------------------------ helpers
def _insp():
    return sa.inspect(op.get_bind())


def _has(table: str) -> bool:
    return _insp().has_table(table)


def _cols(table: str) -> set[str]:
    return {c["name"] for c in _insp().get_columns(table)} if _has(table) else set()


def _require_empty(tables: list[str]) -> None:
    bind = op.get_bind()
    busy = []
    for t in tables:
        if _has(t):
            n = bind.execute(sa.text(f'SELECT COUNT(*) FROM "{t}"')).scalar()
            if n:
                busy.append(f"{t} ({n} rows)")
    if busy:
        raise RuntimeError(
            "Migration 0007 reshapes these tables and does not migrate their data: "
            + ", ".join(busy)
            + ". Delete the (test) rows first, then run the migration again. Nothing was changed."
        )


def _drop_indexes(table: str) -> None:
    """Drop the table's named non-unique-constraint indexes (they are recreated under the new names)."""
    for ix in _insp().get_indexes(table):
        if ix.get("name") and not ix["name"].startswith("sqlite_autoindex"):
            op.drop_index(ix["name"], table_name=table)


def _index(table: str, column: str | list[str], *, unique: bool = False, name: str | None = None) -> None:
    cols = [column] if isinstance(column, str) else column
    name = name or f"ix_{table}_{cols[0]}"
    if name not in {ix["name"] for ix in _insp().get_indexes(table)}:
        op.create_index(name, table, cols, unique=unique)


def _checks(table: str) -> set[str]:
    return {c["name"] for c in _insp().get_check_constraints(table) if c.get("name")}


# ================================================================== upgrade
def upgrade() -> None:
    _require_empty(OLD_TABLES)

    # master data first (crop_registrations points to it)
    if not _has("crops"):
        op.create_table(
            "crops",
            sa.Column("id", sa.String(50), primary_key=True),
            sa.Column("names_by_locale", JSONType, nullable=False),
            sa.Column("aliases", JSONType, nullable=False),
            sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("created_at", TS, nullable=False, server_default=sa.func.now()),
            sa.Column("updated_at", TS, nullable=False, server_default=sa.func.now()),
        )
    if not _has("crop_varieties"):
        op.create_table(
            "crop_varieties",
            sa.Column("id", sa.String(80), primary_key=True),
            sa.Column("crop_id", sa.String(50), sa.ForeignKey("crops.id", ondelete="CASCADE"), nullable=False),
            sa.Column("name", sa.String(200), nullable=False),
            sa.Column("aliases", JSONType, nullable=False),
            sa.Column("variety_type", sa.String(20)),
            sa.Column("names_by_locale", JSONType, nullable=False),
            sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("created_at", TS, nullable=False, server_default=sa.func.now()),
            sa.Column("updated_at", TS, nullable=False, server_default=sa.func.now()),
            sa.CheckConstraint("variety_type IS NULL OR variety_type IN ('hybrid','improved','local')",
                               name="ck_crop_varieties_type"),
        )
        _index("crop_varieties", "crop_id")

    if _has("harvests"):  # never had a flow; replaced by crop_registrations
        _drop_indexes("harvests")
        op.drop_table("harvests")

    _upgrade_media()
    _upgrade_crop_registrations()

    if _has("farms"):  # farmer location -> farmers; field location -> crop_registrations
        _drop_indexes("farms")
        op.drop_table("farms")

    _upgrade_review_actions()
    _upgrade_sessions()
    _upgrade_farmers()

    if not _has("farmer_organizations"):
        op.create_table(
            "farmer_organizations",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("farmer_id", sa.Uuid(), sa.ForeignKey("farmers.id", ondelete="CASCADE"), nullable=False),
            sa.Column("org_name", sa.String(200), nullable=False),
            sa.Column("legal_structure", sa.String(60)),
            sa.Column("registration_number", sa.String(100)),
            sa.Column("member_count", sa.Integer()),
            sa.Column("applicant_role", sa.String(100)),
            sa.Column("created_at", TS, nullable=False, server_default=sa.func.now()),
            sa.Column("updated_at", TS, nullable=False, server_default=sa.func.now()),
        )
        _index("farmer_organizations", "farmer_id", unique=True)
    if not _has("crop_registration_history"):
        op.create_table(
            "crop_registration_history",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("crop_registration_id", sa.Uuid(),
                      sa.ForeignKey("crop_registrations.id", ondelete="CASCADE"), nullable=False),
            sa.Column("version", sa.Integer(), nullable=False),
            sa.Column("data_json", JSONType, nullable=False),
            sa.Column("changed_by", sa.String(200), nullable=False),
            sa.Column("change_type", sa.String(10), nullable=False),
            sa.Column("created_at", TS, nullable=False),
            sa.CheckConstraint("change_type IN ('submit','edit','delete')", name="ck_crop_registration_history_type"),
        )
        _index("crop_registration_history", "crop_registration_id")


def _upgrade_media() -> None:
    if not _has("farm_documents"):
        return
    _drop_indexes("farm_documents")
    op.rename_table("farm_documents", "media")
    with op.batch_alter_table("media") as b:
        b.drop_constraint("ck_farm_documents_type", type_="check")
        for c in ("farmer_id", "farm_id", "crop_id", "doc_type", "caption", "uploaded_at", "updated_at"):
            b.drop_column(c)
        b.alter_column("size_bytes", new_column_name="size", existing_type=sa.BigInteger(), existing_nullable=False)
        b.add_column(sa.Column("owner_type", sa.String(10), nullable=False))
        b.add_column(sa.Column("owner_id", sa.Uuid(), nullable=False))
        b.add_column(sa.Column("purpose", sa.String(20), nullable=False))
        b.add_column(sa.Column("deleted_at", TS))
        b.create_check_constraint("ck_media_owner_type", "owner_type IN ('farmer','crop')")
        b.create_check_constraint("ck_media_purpose", "purpose IN ('crop_photo','org_certificate')")
    _index("media", "wa_media_id")
    _index("media", "sha256")
    _index("media", "purpose")
    _index("media", ["owner_type", "owner_id"], name="ix_media_owner")


def _upgrade_crop_registrations() -> None:
    if not _has("farmer_crops"):
        return
    _drop_indexes("farmer_crops")
    op.rename_table("farmer_crops", "crop_registrations")
    with op.batch_alter_table("crop_registrations") as b:
        for c in ("farm_id", "name_raw", "name_normalized", "season"):
            b.drop_column(c)
        b.alter_column("variety", new_column_name="variety_other_text", existing_type=sa.String(200))
        b.add_column(sa.Column("farmer_id", sa.Uuid(), nullable=False))
        b.add_column(sa.Column("crop_id", sa.String(50), nullable=False))
        b.add_column(sa.Column("latitude", sa.Float()))
        b.add_column(sa.Column("longitude", sa.Float()))
        b.add_column(sa.Column("location_accuracy", sa.Float()))
        b.add_column(sa.Column("area_value", sa.Float(), nullable=False))
        b.add_column(sa.Column("area_unit", sa.String(10), nullable=False))
        b.add_column(sa.Column("area_hectares", sa.Float(), nullable=False))
        b.add_column(sa.Column("variety_type", sa.String(20)))
        b.add_column(sa.Column("variety_id", sa.String(80)))
        b.add_column(sa.Column("variety_unknown", sa.Boolean(), nullable=False, server_default=sa.false()))
        b.add_column(sa.Column("planting_month", sa.Date(), nullable=False))
        b.add_column(sa.Column("expected_harvest_month", sa.Date(), nullable=False))
        b.add_column(sa.Column("expected_qty_value", sa.Float(), nullable=False))
        b.add_column(sa.Column("expected_qty_unit", sa.String(10), nullable=False))
        b.add_column(sa.Column("kg_per_bag", sa.Float()))
        b.add_column(sa.Column("expected_qty_kg", sa.Float(), nullable=False))
        b.add_column(sa.Column("sale_qty_value", sa.Float(), nullable=False))
        b.add_column(sa.Column("sale_qty_kg", sa.Float(), nullable=False))
        b.add_column(sa.Column("status", sa.String(20), nullable=False))
        b.add_column(sa.Column("submitted_at", TS))
        b.add_column(sa.Column("review_note", sa.Text()))
        b.add_column(sa.Column("review_requested_fields", JSONType))
        b.add_column(sa.Column("reviewed_by", sa.String(200)))
        b.add_column(sa.Column("reviewed_at", TS))
        b.add_column(sa.Column("version", sa.Integer(), nullable=False, server_default="1"))
        b.add_column(sa.Column("deleted_at", TS))
        b.create_foreign_key("fk_crop_registrations_farmer_id", "farmers", ["farmer_id"], ["id"], ondelete="CASCADE")
        b.create_foreign_key("fk_crop_registrations_crop_id", "crops", ["crop_id"], ["id"])
        b.create_foreign_key("fk_crop_registrations_variety_id", "crop_varieties", ["variety_id"], ["id"])
        for name, sql in CROP_REG_CHECKS.items():
            b.create_check_constraint(name, sql)
    for c in ("farmer_id", "crop_id", "expected_harvest_month", "status", "deleted_at"):
        _index("crop_registrations", c)


def _upgrade_review_actions() -> None:
    if not _has("verifications"):
        return
    _drop_indexes("verifications")
    op.rename_table("verifications", "review_actions")
    with op.batch_alter_table("review_actions") as b:
        b.drop_constraint("ck_verifications_status", type_="check")
        for c in ("farmer_id", "status", "reviewer", "notes", "updated_at"):
            b.drop_column(c)
        b.add_column(sa.Column("entity_type", sa.String(10), nullable=False))
        b.add_column(sa.Column("entity_id", sa.Uuid(), nullable=False))
        b.add_column(sa.Column("action", sa.String(20), nullable=False))
        b.add_column(sa.Column("note", sa.Text()))
        b.add_column(sa.Column("requested_fields", JSONType))
        b.add_column(sa.Column("ops_user_id", sa.String(200)))
        b.create_check_constraint("ck_review_actions_entity_type", "entity_type IN ('farmer','crop')")
        b.create_check_constraint("ck_review_actions_action", "action IN ('approve','reject','request_info')")
    _index("review_actions", ["entity_type", "entity_id"], name="ix_review_actions_entity")


def _upgrade_sessions() -> None:
    if not _has("conversations"):
        return
    _drop_indexes("conversations")
    op.rename_table("conversations", "conversation_sessions")
    with op.batch_alter_table("conversation_sessions") as b:
        b.drop_column("farmer_id")  # re-added below: optional now, and SET NULL instead of CASCADE
        b.drop_column("active_flow")
        b.alter_column("stage", new_column_name="current_step", existing_type=sa.String(40), nullable=True)
        b.alter_column("resume_stage", new_column_name="resume_step", existing_type=sa.String(40))
        b.alter_column("draft", new_column_name="answers", existing_type=JSONType, existing_nullable=False)
        b.alter_column("last_interaction_at", new_column_name="last_activity_at", existing_type=TS)
        b.add_column(sa.Column("phone", sa.String(32), nullable=False))
        b.add_column(sa.Column("farmer_id", sa.Uuid()))
        b.add_column(sa.Column("current_flow", sa.String(40)))
        b.add_column(sa.Column("editing_entity_id", sa.Uuid()))
        b.create_foreign_key("fk_conversation_sessions_farmer_id", "farmers", ["farmer_id"], ["id"], ondelete="SET NULL")
    _index("conversation_sessions", "phone", unique=True)
    for c in ("farmer_id", "current_step", "last_inbound_at", "last_activity_at", "handoff"):
        _index("conversation_sessions", c)


def _upgrade_farmers() -> None:
    cols = _cols("farmers")
    if "registration_status" not in cols:
        return
    _drop_indexes("farmers")
    existing = _checks("farmers")
    with op.batch_alter_table("farmers") as b:
        for name in FARMER_CHECKS_OLD:
            if name in existing:
                b.drop_constraint(name, type_="check")
        b.drop_column("registration_status")
        b.drop_column("verification_status")
        b.alter_column("preferred_language", new_column_name="language", existing_type=sa.String(10),
                       nullable=False, server_default="en")
        b.alter_column("country", existing_type=sa.String(2), nullable=False, server_default="KE")
        b.add_column(sa.Column("farmer_type", sa.String(20)))
        b.add_column(sa.Column("farmer_type_other", sa.String(200)))
        b.add_column(sa.Column("state", sa.String(100)))
        b.add_column(sa.Column("district", sa.String(100)))
        b.add_column(sa.Column("village", sa.String(200)))
        b.add_column(sa.Column("consent_text_version", sa.String(20)))
        b.add_column(sa.Column("status", sa.String(20), nullable=False, server_default="in_progress"))
        b.add_column(sa.Column("submitted_at", TS))
        b.add_column(sa.Column("review_note", sa.Text()))
        b.add_column(sa.Column("review_requested_fields", JSONType))
        b.add_column(sa.Column("reviewed_by", sa.String(200)))
        b.add_column(sa.Column("reviewed_at", TS))
        b.add_column(sa.Column("name_match_status", sa.String(10)))
        b.add_column(sa.Column("name_match_score", sa.Numeric(5, 2)))
        b.add_column(sa.Column("id_extracted_name", sa.Text()))
        b.add_column(sa.Column("face_match_status", sa.String(16)))
        b.add_column(sa.Column("face_match_score", sa.Numeric(7, 3)))
        b.add_column(sa.Column("verification_provider_ref", sa.String(200)))
        b.add_column(sa.Column("verification_checked_at", TS))
        for name, sql in FARMER_CHECKS_NEW.items():
            b.create_check_constraint(name, sql)
    _index("farmers", "wa_id", unique=True)
    for c in ("status", "id_document_status", "selfie_status"):
        _index("farmers", c)


# ================================================================== downgrade
def downgrade() -> None:
    _require_empty(NEW_TABLES)
    for t in ("crop_registration_history", "farmer_organizations"):
        if _has(t):
            _drop_indexes(t)
            op.drop_table(t)
    _downgrade_farmers()
    _downgrade_sessions()
    _downgrade_review_actions()

    if not _has("farms"):
        op.create_table(
            "farms",
            sa.Column("farmer_id", sa.Uuid(), sa.ForeignKey("farmers.id", ondelete="CASCADE"), nullable=False),
            sa.Column("name", sa.String(200)),
            sa.Column("full_address_text", sa.Text(), nullable=False),
            sa.Column("latitude", sa.Float()),
            sa.Column("longitude", sa.Float()),
            sa.Column("location_name", sa.String(300)),
            sa.Column("location_address", sa.String(500)),
            sa.Column("cultivation_area", sa.Float()),
            sa.Column("area_unit", sa.String(20)),
            sa.Column("area_hectares", sa.Float()),
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("created_at", TS, nullable=False, server_default=sa.func.now()),
            sa.Column("updated_at", TS, nullable=False, server_default=sa.func.now()),
        )
        _index("farms", "farmer_id")

    _downgrade_crop_registrations()
    _downgrade_media()

    if not _has("harvests"):
        op.create_table(
            "harvests",
            sa.Column("farmer_id", sa.Uuid(), sa.ForeignKey("farmers.id", ondelete="CASCADE"), nullable=False),
            sa.Column("farm_id", sa.Uuid(), sa.ForeignKey("farms.id", ondelete="CASCADE"), nullable=False),
            sa.Column("crop_id", sa.Uuid(), sa.ForeignKey("farmer_crops.id", ondelete="CASCADE"), nullable=False),
            sa.Column("quantity", sa.Float()),
            sa.Column("quantity_unit", sa.String(30)),
            sa.Column("bag_weight_kg", sa.Float()),
            sa.Column("expected_harvest_date", sa.Date()),
            sa.Column("readiness", sa.String(20)),
            sa.Column("quality_grade", sa.String(50)),
            sa.Column("expected_price", sa.Float()),
            sa.Column("price_currency", sa.String(3)),
            sa.Column("availability_location", sa.String(500)),
            sa.Column("status", sa.String(20), nullable=False),
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("created_at", TS, nullable=False, server_default=sa.func.now()),
            sa.Column("updated_at", TS, nullable=False, server_default=sa.func.now()),
            sa.CheckConstraint("readiness IS NULL OR readiness IN ('READY_NOW','WITHIN_2_WEEKS','LATER')",
                               name="ck_harvests_readiness"),
        )
        for c in ("farmer_id", "farm_id", "crop_id", "expected_harvest_date", "status"):
            _index("harvests", c)

    for t in ("crop_varieties", "crops"):
        if _has(t):
            _drop_indexes(t)
            op.drop_table(t)


def _downgrade_farmers() -> None:
    if "registration_status" in _cols("farmers"):
        return
    _drop_indexes("farmers")
    existing = _checks("farmers")
    with op.batch_alter_table("farmers") as b:
        for name in FARMER_CHECKS_NEW:
            if name in existing:
                b.drop_constraint(name, type_="check")
        for c in ("farmer_type", "farmer_type_other", "state", "district", "village", "consent_text_version", "status",
                  "submitted_at", "review_note", "review_requested_fields", "reviewed_by", "reviewed_at",
                  "name_match_status", "name_match_score", "id_extracted_name", "face_match_status", "face_match_score",
                  "verification_provider_ref", "verification_checked_at"):
            b.drop_column(c)
        b.alter_column("language", new_column_name="preferred_language", existing_type=sa.String(10),
                       nullable=True, server_default=None)
        b.alter_column("country", existing_type=sa.String(2), nullable=True, server_default=None)
        b.add_column(sa.Column("registration_status", sa.String(20), nullable=False))
        b.add_column(sa.Column("verification_status", sa.String(20), nullable=False))
        for name, sql in FARMER_CHECKS_OLD.items():
            b.create_check_constraint(name, sql)
    _index("farmers", "wa_id", unique=True)
    for c in ("registration_status", "verification_status", "id_document_status", "selfie_status"):
        _index("farmers", c)


def _downgrade_sessions() -> None:
    if not _has("conversation_sessions"):
        return
    _drop_indexes("conversation_sessions")
    op.rename_table("conversation_sessions", "conversations")
    with op.batch_alter_table("conversations") as b:
        for c in ("phone", "farmer_id", "current_flow", "editing_entity_id"):
            b.drop_column(c)
        b.alter_column("current_step", new_column_name="stage", existing_type=sa.String(40), nullable=False)
        b.alter_column("resume_step", new_column_name="resume_stage", existing_type=sa.String(40))
        b.alter_column("answers", new_column_name="draft", existing_type=JSONType, existing_nullable=False)
        b.alter_column("last_activity_at", new_column_name="last_interaction_at", existing_type=TS)
        b.add_column(sa.Column("farmer_id", sa.Uuid(), nullable=False))
        b.add_column(sa.Column("active_flow", sa.String(40)))
        b.create_foreign_key("fk_conversations_farmer_id", "farmers", ["farmer_id"], ["id"], ondelete="CASCADE")
    _index("conversations", "farmer_id", unique=True)
    for c in ("stage", "last_inbound_at", "last_interaction_at", "handoff"):
        _index("conversations", c)


def _downgrade_review_actions() -> None:
    if not _has("review_actions"):
        return
    _drop_indexes("review_actions")
    op.rename_table("review_actions", "verifications")
    with op.batch_alter_table("verifications") as b:
        b.drop_constraint("ck_review_actions_entity_type", type_="check")
        b.drop_constraint("ck_review_actions_action", type_="check")
        for c in ("entity_type", "entity_id", "action", "note", "requested_fields", "ops_user_id"):
            b.drop_column(c)
        b.add_column(sa.Column("farmer_id", sa.Uuid(), nullable=False))
        b.add_column(sa.Column("status", sa.String(20), nullable=False))
        b.add_column(sa.Column("reviewer", sa.String(200)))
        b.add_column(sa.Column("notes", sa.Text()))
        b.add_column(sa.Column("updated_at", TS, nullable=False, server_default=sa.func.now()))
        b.create_foreign_key("fk_verifications_farmer_id", "farmers", ["farmer_id"], ["id"], ondelete="CASCADE")
        b.create_check_constraint("ck_verifications_status", "status IN ('PENDING','VERIFIED','REJECTED','NEEDS_MORE_INFO')")
    _index("verifications", "farmer_id")
    _index("verifications", "status")


def _downgrade_crop_registrations() -> None:
    if not _has("crop_registrations"):
        return
    _drop_indexes("crop_registrations")
    existing = _checks("crop_registrations")
    op.rename_table("crop_registrations", "farmer_crops")
    with op.batch_alter_table("farmer_crops") as b:
        for name in CROP_REG_CHECKS:
            if name in existing:
                b.drop_constraint(name, type_="check")
        for c in ("farmer_id", "crop_id", "latitude", "longitude", "location_accuracy", "area_value", "area_unit",
                  "area_hectares", "variety_type", "variety_id", "variety_unknown", "planting_month",
                  "expected_harvest_month", "expected_qty_value", "expected_qty_unit", "kg_per_bag", "expected_qty_kg",
                  "sale_qty_value", "sale_qty_kg", "status", "submitted_at", "review_note", "review_requested_fields",
                  "reviewed_by", "reviewed_at", "version", "deleted_at"):
            b.drop_column(c)
        b.alter_column("variety_other_text", new_column_name="variety", existing_type=sa.String(200))
        b.add_column(sa.Column("farm_id", sa.Uuid(), nullable=False))
        b.add_column(sa.Column("name_raw", sa.String(200), nullable=False))
        b.add_column(sa.Column("name_normalized", sa.String(200), nullable=False))
        b.add_column(sa.Column("season", sa.String(100)))
        b.create_foreign_key("fk_farmer_crops_farm_id", "farms", ["farm_id"], ["id"], ondelete="CASCADE")
    _index("farmer_crops", "farm_id")
    _index("farmer_crops", "name_normalized")


def _downgrade_media() -> None:
    if not _has("media"):
        return
    _drop_indexes("media")
    op.rename_table("media", "farm_documents")
    with op.batch_alter_table("farm_documents") as b:
        b.drop_constraint("ck_media_owner_type", type_="check")
        b.drop_constraint("ck_media_purpose", type_="check")
        for c in ("owner_type", "owner_id", "purpose", "deleted_at"):
            b.drop_column(c)
        b.alter_column("size", new_column_name="size_bytes", existing_type=sa.BigInteger(), existing_nullable=False)
        b.add_column(sa.Column("farmer_id", sa.Uuid(), nullable=False))
        b.add_column(sa.Column("farm_id", sa.Uuid()))
        b.add_column(sa.Column("crop_id", sa.Uuid()))
        b.add_column(sa.Column("doc_type", sa.String(20), nullable=False))
        b.add_column(sa.Column("caption", sa.String(1024)))
        b.add_column(sa.Column("uploaded_at", TS, nullable=False))
        b.add_column(sa.Column("updated_at", TS, nullable=False, server_default=sa.func.now()))
        b.create_foreign_key("fk_farm_documents_farmer_id", "farmers", ["farmer_id"], ["id"], ondelete="CASCADE")
        b.create_foreign_key("fk_farm_documents_farm_id", "farms", ["farm_id"], ["id"], ondelete="SET NULL")
        b.create_foreign_key("fk_farm_documents_crop_id", "farmer_crops", ["crop_id"], ["id"], ondelete="SET NULL")
        b.create_check_constraint("ck_farm_documents_type", "doc_type IN ('FARM_PHOTO','CROP_PHOTO','OTHER')")
    for c in ("farmer_id", "farm_id", "crop_id", "doc_type", "sha256", "wa_media_id"):
        _index("farm_documents", c)
