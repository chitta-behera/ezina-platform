"""matching: admin_areas (seeded), matches, match_events, matching_config (+ config_changes), match_triggers,
job_runs, job_locks, farmer_match_notifications (shared outbox read by ezina-connect); buyers.show_company_to_farmers;
buying_request_locations.admin_area_id (filled from the location text)

Revision ID: core_0004
Revises: core_0003
Create Date: 2026-12-10

Inspector-guarded and safe on a database with rows. admin_areas is seeded from app/geo/data/admin_areas.csv (Kenya
counties and sub-counties, Botswana districts and towns, Indian states); missing rows are added, existing ones are
left alone. The downgrade refuses, changing nothing, while any match exists.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from app.geo.resolve import AreaIndex, load_csv

revision = "core_0004"
down_revision = "core_0003"
branch_labels = None
depends_on = None

NEW_TABLES = ["farmer_match_notifications", "job_locks", "job_runs", "match_triggers", "config_changes",
              "matching_config", "match_events", "matches", "admin_areas"]


def _json():
    return sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def _columns(insp, table: str) -> set[str]:
    return {c["name"] for c in insp.get_columns(table)}


def _seed_areas(bind) -> None:
    have = {r[0] for r in bind.execute(sa.text("SELECT id FROM admin_areas"))}
    rows = [a for a in load_csv() if a.id not in have]
    t = sa.table("admin_areas", sa.column("id"), sa.column("country"), sa.column("level"), sa.column("kind"),
                 sa.column("parent_id"), sa.column("name"), sa.column("aliases", sa.JSON()), sa.column("lat"),
                 sa.column("lng"), sa.column("active"))
    for level in (1, 2):  # parents first
        batch = [dict(id=a.id, country=a.country, level=a.level, kind=a.kind, parent_id=a.parent_id, name=a.name,
                      aliases=list(a.aliases), lat=a.lat, lng=a.lng, active=True) for a in rows if a.level == level]
        if batch:
            op.bulk_insert(t, batch)


def _resolve_locations(bind) -> None:
    ix = AreaIndex.build(load_csv())
    rows = bind.execute(sa.text(
        "SELECT l.id, l.location_text, r.country FROM buying_request_locations l "
        "JOIN buying_requests r ON r.id = l.buying_request_id WHERE l.admin_area_id IS NULL")).all()
    for lid, text, country in rows:
        a = ix.match_text(text, country) or ix.find_in(text, country)
        if a is not None:
            bind.execute(sa.text("UPDATE buying_request_locations SET admin_area_id = :a WHERE id = :i"),
                         {"a": a.id, "i": lid})


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)

    if not insp.has_table('admin_areas'):
        op.create_table('admin_areas',
            sa.Column('id', sa.String(length=20), nullable=False),
            sa.Column('country', sa.String(length=2), nullable=False),
            sa.Column('level', sa.Integer(), nullable=False),
            sa.Column('kind', sa.String(length=20), nullable=False),
            sa.Column('parent_id', sa.String(length=20), nullable=True),
            sa.Column('name', sa.String(length=120), nullable=False),
            sa.Column('aliases', _json(), nullable=False),
            sa.Column('lat', sa.Float(), nullable=True),
            sa.Column('lng', sa.Float(), nullable=True),
            sa.Column('active', sa.Boolean(), server_default=sa.true(), nullable=False),
            sa.CheckConstraint('level IN (1, 2)', name='ck_admin_areas_level'),
            sa.ForeignKeyConstraint(['parent_id'], ['admin_areas.id'], ),
            sa.PrimaryKeyConstraint('id')
            )
        op.create_index('ix_admin_areas_country_level', 'admin_areas', ['country', 'level'], unique=False)
        op.create_index(op.f('ix_admin_areas_parent_id'), 'admin_areas', ['parent_id'], unique=False)
    if not insp.has_table('matches'):
        op.create_table('matches',
            sa.Column('crop_registration_id', sa.Uuid(), nullable=False),
            sa.Column('buying_request_id', sa.Uuid(), nullable=False),
            sa.Column('farmer_id', sa.Uuid(), nullable=False),
            sa.Column('buyer_id', sa.Uuid(), nullable=False),
            sa.Column('crop_id', sa.String(length=50), nullable=False),
            sa.Column('country', sa.String(length=2), nullable=True),
            sa.Column('farm_area_id', sa.String(length=20), nullable=True),
            sa.Column('score', sa.Integer(), nullable=False),
            sa.Column('score_breakdown', _json(), nullable=False),
            sa.Column('reasons', _json(), nullable=False),
            sa.Column('flags', _json(), nullable=False),
            sa.Column('status', sa.String(length=20), nullable=False),
            sa.Column('status_reason', sa.Text(), nullable=True),
            sa.Column('declined_by', sa.String(length=10), nullable=True),
            sa.Column('crop_version', sa.Integer(), nullable=False),
            sa.Column('request_version', sa.Integer(), nullable=False),
            sa.Column('snapshot', _json(), nullable=False),
            sa.Column('ops_reviewed_by', sa.Uuid(), nullable=True),
            sa.Column('ops_reviewed_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('ops_note', sa.Text(), nullable=True),
            sa.Column('notified_farmer_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('notified_buyer_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('buyer_digest_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('farmer_response', sa.String(length=20), nullable=True),
            sa.Column('farmer_responded_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('buyer_response', sa.String(length=20), nullable=True),
            sa.Column('buyer_responded_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('connected_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('last_scored_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('version', sa.Integer(), nullable=False),
            sa.Column('id', sa.Uuid(), nullable=False),
            sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.CheckConstraint("buyer_response IS NULL OR buyer_response IN ('interested','not_interested')", name='ck_matches_buyer_response'),
            sa.CheckConstraint("farmer_response IS NULL OR farmer_response IN ('interested','not_interested')", name='ck_matches_farmer_response'),
            sa.CheckConstraint("status IN ('suggested','ops_approved','notified','farmer_interested','buyer_interested','both_interested','connected','ops_rejected','declined','invalidated','expired')", name='ck_matches_status'),
            sa.CheckConstraint('score >= 0 AND score <= 100', name='ck_matches_score'),
            sa.ForeignKeyConstraint(['buyer_id'], ['users.id'], ondelete='CASCADE'),
            sa.ForeignKeyConstraint(['buying_request_id'], ['buying_requests.id'], ondelete='CASCADE'),
            sa.ForeignKeyConstraint(['crop_registration_id'], ['crop_registrations.id'], ondelete='CASCADE'),
            sa.ForeignKeyConstraint(['farmer_id'], ['farmers.id'], ondelete='CASCADE'),
            sa.PrimaryKeyConstraint('id'),
            sa.UniqueConstraint('crop_registration_id', 'buying_request_id', name='uq_matches_pair')
            )
        op.create_index('ix_matches_buyer', 'matches', ['buyer_id'], unique=False)
        op.create_index(op.f('ix_matches_crop_id'), 'matches', ['crop_id'], unique=False)
        op.create_index('ix_matches_farmer', 'matches', ['farmer_id'], unique=False)
        op.create_index('ix_matches_request', 'matches', ['buying_request_id'], unique=False)
        op.create_index('ix_matches_status_score', 'matches', ['status', 'score'], unique=False)
    if not insp.has_table('match_events'):
        op.create_table('match_events',
            sa.Column('match_id', sa.Uuid(), nullable=False),
            sa.Column('event', sa.String(length=30), nullable=False),
            sa.Column('from_status', sa.String(length=20), nullable=True),
            sa.Column('to_status', sa.String(length=20), nullable=True),
            sa.Column('actor', sa.String(length=10), nullable=False),
            sa.Column('actor_id', sa.String(length=64), nullable=True),
            sa.Column('note', sa.Text(), nullable=True),
            sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('id', sa.Uuid(), nullable=False),
            sa.CheckConstraint("actor IN ('system','ops','farmer','buyer')", name='ck_match_events_actor'),
            sa.ForeignKeyConstraint(['match_id'], ['matches.id'], ondelete='CASCADE'),
            sa.PrimaryKeyConstraint('id')
            )
        op.create_index(op.f('ix_match_events_match_id'), 'match_events', ['match_id'], unique=False)
    if not insp.has_table('matching_config'):
        op.create_table('matching_config',
            sa.Column('key', sa.String(length=50), nullable=False),
            sa.Column('value', _json(), nullable=False),
            sa.Column('updated_by', sa.Uuid(), nullable=True),
            sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint('key')
            )
    if not insp.has_table('config_changes'):
        op.create_table('config_changes',
            sa.Column('key', sa.String(length=50), nullable=False),
            sa.Column('old_value', _json(), nullable=True),
            sa.Column('new_value', _json(), nullable=True),
            sa.Column('changed_by', sa.Uuid(), nullable=True),
            sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('id', sa.Uuid(), nullable=False),
            sa.PrimaryKeyConstraint('id')
            )
        op.create_index(op.f('ix_config_changes_key'), 'config_changes', ['key'], unique=False)
    if not insp.has_table('match_triggers'):
        op.create_table('match_triggers',
            sa.Column('entity_type', sa.String(length=10), nullable=False),
            sa.Column('entity_id', sa.Uuid(), nullable=False),
            sa.Column('reason', sa.String(length=40), nullable=False),
            sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('processed_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('error', sa.Text(), nullable=True),
            sa.Column('id', sa.Uuid(), nullable=False),
            sa.CheckConstraint("entity_type IN ('crop','request','farmer','buyer')", name='ck_match_triggers_entity'),
            sa.PrimaryKeyConstraint('id')
            )
        op.create_index('ix_match_triggers_due', 'match_triggers', ['processed_at', 'created_at'], unique=False)
    if not insp.has_table('job_runs'):
        op.create_table('job_runs',
            sa.Column('job', sa.String(length=40), nullable=False),
            sa.Column('started_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('status', sa.String(length=10), nullable=False),
            sa.Column('counts', _json(), nullable=False),
            sa.Column('error', sa.Text(), nullable=True),
            sa.Column('params', _json(), nullable=False),
            sa.Column('id', sa.Uuid(), nullable=False),
            sa.PrimaryKeyConstraint('id')
            )
        op.create_index('ix_job_runs_job_started', 'job_runs', ['job', 'started_at'], unique=False)
    if not insp.has_table('job_locks'):
        op.create_table('job_locks',
            sa.Column('name', sa.String(length=40), nullable=False),
            sa.Column('holder', sa.String(length=64), nullable=True),
            sa.Column('locked_until', sa.DateTime(timezone=True), nullable=True),
            sa.PrimaryKeyConstraint('name')
            )
    if not insp.has_table('farmer_match_notifications'):
        op.create_table('farmer_match_notifications',
            sa.Column('id', sa.Uuid(), primary_key=True),
            sa.Column('farmer_id', sa.Uuid(), sa.ForeignKey('farmers.id', ondelete='CASCADE'), nullable=False),
            sa.Column('match_id', sa.Uuid(), nullable=False),
            sa.Column('crop_registration_id', sa.Uuid()),
            sa.Column('kind', sa.String(20), nullable=False),
            sa.Column('payload', _json(), nullable=False),
            sa.Column('status', sa.String(10), nullable=False),
            sa.Column('attempts', sa.Integer(), nullable=False),
            sa.Column('next_attempt_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('last_error', sa.Text()),
            sa.Column('result', sa.String(60)),
            sa.Column('message_id', sa.Uuid()),
            sa.Column('sent_at', sa.DateTime(timezone=True)),
            sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.CheckConstraint("kind IN ('match_found','match_connected')", name='ck_farmer_match_notifications_kind'),
            sa.CheckConstraint("status IN ('pending','sent','skipped','failed','cancelled')",
                               name='ck_farmer_match_notifications_status'),
        )
        op.create_index('ix_farmer_match_notifications_due', 'farmer_match_notifications', ['status', 'next_attempt_at'])
        op.create_index('ix_farmer_match_notifications_farmer', 'farmer_match_notifications', ['farmer_id', 'created_at'])
        op.create_index(op.f('ix_farmer_match_notifications_match_id'), 'farmer_match_notifications', ['match_id'])

    _seed_areas(bind)

    if "show_company_to_farmers" not in _columns(insp, "buyers"):
        with op.batch_alter_table("buyers") as b:
            b.add_column(sa.Column("show_company_to_farmers", sa.Boolean(), server_default=sa.false(), nullable=False))
    if "admin_area_id" not in _columns(insp, "buying_request_locations"):
        with op.batch_alter_table("buying_request_locations") as b:
            b.add_column(sa.Column("admin_area_id", sa.String(20)))
            b.create_index("ix_buying_request_locations_admin_area_id", ["admin_area_id"])
            b.create_foreign_key("fk_buying_request_locations_admin_area", "admin_areas", ["admin_area_id"], ["id"])
    _resolve_locations(bind)


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if insp.has_table("matches") and bind.execute(sa.text("SELECT count(*) FROM matches")).scalar():
        raise RuntimeError("matches has rows; downgrade refused, nothing was changed")
    if "admin_area_id" in _columns(insp, "buying_request_locations"):
        with op.batch_alter_table("buying_request_locations") as b:
            b.drop_constraint("fk_buying_request_locations_admin_area", type_="foreignkey")
            b.drop_index("ix_buying_request_locations_admin_area_id")
            b.drop_column("admin_area_id")
    if "show_company_to_farmers" in _columns(insp, "buyers"):
        with op.batch_alter_table("buyers") as b:
            b.drop_column("show_company_to_farmers")
    for t in NEW_TABLES:
        if insp.has_table(t):
            op.drop_table(t)
