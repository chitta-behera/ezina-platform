"""price intelligence: price_observations, price_stats, market_data_imports

Revision ID: core_0005
Revises: core_0004
Create Date: 2026-12-10

Inspector-guarded; new tables only. The downgrade drops them (statistics can be recomputed; imported market rows are
lost, so it refuses while any import exists).
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "core_0005"
down_revision = "core_0004"
branch_labels = None
depends_on = None

NEW_TABLES = ["price_stats", "price_observations", "market_data_imports"]


def _json():
    return sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)

    if not insp.has_table('price_observations'):
        op.create_table('price_observations',
            sa.Column('source', sa.String(length=10), nullable=False),
            sa.Column('source_ref_id', sa.String(length=80), nullable=False),
            sa.Column('country', sa.String(length=2), nullable=False),
            sa.Column('crop_id', sa.String(length=50), nullable=False),
            sa.Column('variety_id', sa.String(length=80), nullable=True),
            sa.Column('grade', sa.String(length=30), nullable=False),
            sa.Column('admin_area_id', sa.String(length=20), nullable=True),
            sa.Column('market_text', sa.String(length=120), nullable=True),
            sa.Column('price_per_kg', sa.Numeric(precision=14, scale=4), nullable=False),
            sa.Column('currency', sa.String(length=3), nullable=False),
            sa.Column('observed_at', sa.Date(), nullable=False),
            sa.Column('buyer_id', sa.Uuid(), nullable=True),
            sa.Column('import_id', sa.Uuid(), nullable=True),
            sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('id', sa.Uuid(), nullable=False),
            sa.CheckConstraint("source IN ('offers','deals','market')", name='ck_price_observations_source'),
            sa.CheckConstraint('price_per_kg > 0', name='ck_price_observations_price'),
            sa.PrimaryKeyConstraint('id')
            )
        op.create_index(op.f('ix_price_observations_import_id'), 'price_observations', ['import_id'], unique=False)
        op.create_index('ix_price_observations_lookup', 'price_observations', ['country', 'crop_id', 'observed_at'], unique=False)
        op.create_index('ix_price_observations_source_ref', 'price_observations', ['source', 'source_ref_id'], unique=False)
    if not insp.has_table('price_stats'):
        op.create_table('price_stats',
            sa.Column('country', sa.String(length=2), nullable=False),
            sa.Column('crop_id', sa.String(length=50), nullable=False),
            sa.Column('grade', sa.String(length=30), nullable=False),
            sa.Column('area_key', sa.String(length=20), nullable=False),
            sa.Column('area_level', sa.Integer(), nullable=False),
            sa.Column('period_type', sa.String(length=5), nullable=False),
            sa.Column('period_start', sa.Date(), nullable=False),
            sa.Column('source', sa.String(length=10), nullable=False),
            sa.Column('currency', sa.String(length=3), nullable=False),
            sa.Column('median', sa.Numeric(precision=14, scale=4), nullable=False),
            sa.Column('p25', sa.Numeric(precision=14, scale=4), nullable=False),
            sa.Column('p75', sa.Numeric(precision=14, scale=4), nullable=False),
            sa.Column('min', sa.Numeric(precision=14, scale=4), nullable=False),
            sa.Column('max', sa.Numeric(precision=14, scale=4), nullable=False),
            sa.Column('n_obs', sa.Integer(), nullable=False),
            sa.Column('n_buyers', sa.Integer(), nullable=False),
            sa.Column('source_counts', _json(), nullable=False),
            sa.Column('change_pct', sa.Numeric(precision=8, scale=2), nullable=True),
            sa.Column('published', sa.Boolean(), nullable=False),
            sa.Column('computed_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('id', sa.Uuid(), nullable=False),
            sa.CheckConstraint("period_type IN ('week','month')", name='ck_price_stats_period'),
            sa.CheckConstraint("source IN ('offers','deals','market','combined')", name='ck_price_stats_source'),
            sa.PrimaryKeyConstraint('id'),
            sa.UniqueConstraint('country', 'crop_id', 'grade', 'area_key', 'period_type', 'period_start', 'source', name='uq_price_stats_group')
            )
        op.create_index('ix_price_stats_lookup', 'price_stats', ['country', 'crop_id', 'area_key', 'period_type', 'period_start'], unique=False)
    if not insp.has_table('market_data_imports'):
        op.create_table('market_data_imports',
            sa.Column('filename', sa.String(length=200), nullable=False),
            sa.Column('uploaded_by', sa.Uuid(), nullable=True),
            sa.Column('rows_total', sa.Integer(), nullable=False),
            sa.Column('rows_imported', sa.Integer(), nullable=False),
            sa.Column('errors', _json(), nullable=False),
            sa.Column('status', sa.String(length=10), nullable=False),
            sa.Column('note', sa.Text(), nullable=True),
            sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('id', sa.Uuid(), nullable=False),
            sa.PrimaryKeyConstraint('id')
            )


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if insp.has_table("market_data_imports") and bind.execute(sa.text("SELECT count(*) FROM market_data_imports")).scalar():
        raise RuntimeError("market_data_imports has rows; downgrade refused, nothing was changed")
    for t in NEW_TABLES:
        if insp.has_table(t):
            op.drop_table(t)
