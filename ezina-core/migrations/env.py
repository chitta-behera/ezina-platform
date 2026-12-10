"""Alembic environment for the whole shared database, owned by ezina-core.

Two lines of revisions meet in core_0002: the farmer / crop / WhatsApp tables (0001-0008, models in the shared
`ezina_domain` package, formerly migrated by ezina-connect) and the accounts / buyers tables (core_0001, `app.models`).
The history lives in `alembic_version_core`.

A database migrated before the move still has ezina-connect's old version table `alembic_version`: it is adopted
automatically on the first run (its revision is recorded here and the old table is dropped), so nothing is run twice.
"""
import asyncio
import logging
from logging.config import fileConfig

import sqlalchemy as sa
from alembic import context
from alembic.script import ScriptDirectory
from sqlalchemy.ext.asyncio import create_async_engine

import app.models  # noqa: F401  (users, buyers, ...)
import ezina_domain.models  # noqa: F401  (farmers, crops, messages, ...)
from app.config import get_settings
from app.database import Base as CoreBase
from app.database import normalize_database_url
from ezina_domain.database import Base as DomainBase

config = context.config
if config.config_file_name:
    fileConfig(config.config_file_name)
log = logging.getLogger("alembic.env")
target_metadata = [CoreBase.metadata, DomainBase.metadata]
KNOWN_TABLES = set(CoreBase.metadata.tables) | set(DomainBase.metadata.tables)
URL, CONNECT_ARGS = normalize_database_url(get_settings().database_url)
VERSION_TABLE = "alembic_version_core"
LEGACY_VERSION_TABLE = "alembic_version"  # ezina-connect's history before the move


def include_object(obj, name, type_, reflected, compare_to):
    """Autogenerate looks only at tables these models define (never the version tables or anything else)."""
    if type_ == "table":
        return name in KNOWN_TABLES
    table = getattr(obj, "table", None)
    return table is None or table.name in KNOWN_TABLES


def adopt_legacy_history(connection) -> None:
    insp = sa.inspect(connection)
    if not insp.has_table(LEGACY_VERSION_TABLE):
        return
    legacy = list(connection.execute(sa.text(f"SELECT version_num FROM {LEGACY_VERSION_TABLE}")).scalars())
    script = ScriptDirectory.from_config(config)
    for rev in legacy:
        try:
            known = script.get_revision(rev) is not None
        except Exception:  # alembic raises for ids it can't resolve
            known = False
        if not known:
            raise RuntimeError(f"{LEGACY_VERSION_TABLE} holds unknown revision {rev!r}; nothing was changed")
    vt = sa.Table(VERSION_TABLE, sa.MetaData(), sa.Column("version_num", sa.String(32), nullable=False),
                  sa.PrimaryKeyConstraint("version_num", name=f"{VERSION_TABLE}_pkc"))
    vt.create(connection, checkfirst=True)
    current = list(connection.execute(sa.select(vt.c.version_num)).scalars())
    for rev in legacy:
        covered = any(rev == c or rev in {r.revision for r in script.iterate_revisions(c, "base")} for c in current)
        if not covered:
            connection.execute(vt.insert().values(version_num=rev))
            log.info("adopted ezina-connect's migration history at revision %s", rev)
    connection.execute(sa.text(f"DROP TABLE {LEGACY_VERSION_TABLE}"))
    connection.commit()


def _configure(**kw) -> None:
    context.configure(target_metadata=target_metadata, compare_type=True, version_table=VERSION_TABLE,
                      include_object=include_object, render_as_batch=True, **kw)


def run_migrations_offline() -> None:
    _configure(url=URL, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def _run(connection) -> None:
    adopt_legacy_history(connection)
    if connection.in_transaction():  # the check above autobegins; alembic must start (and commit) its own
        connection.commit()
    _configure(connection=connection)
    with context.begin_transaction():
        context.run_migrations()


async def run_migrations_online() -> None:
    engine = create_async_engine(URL, connect_args=CONNECT_ARGS)
    async with engine.connect() as conn:
        await conn.run_sync(_run)
    await engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_migrations_online())
