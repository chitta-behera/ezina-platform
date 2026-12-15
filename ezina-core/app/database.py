"""Async SQLAlchemy engine and declarative base (the same database as ezina-connect, separate tables)."""
from __future__ import annotations

import ssl
import uuid
from datetime import UTC, datetime
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from sqlalchemy import DateTime, Uuid, func, text
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow() -> datetime:
    return datetime.now(UTC)


def aware(dt: datetime | None) -> datetime | None:
    """SQLite returns naive datetimes; normalise to UTC-aware."""
    if dt is not None and dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt


class Base(DeclarativeBase):
    pass


class UUIDPk:
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, server_default=func.now(), nullable=False
    )


def normalize_database_url(url: str) -> tuple[str, dict]:
    """Accept Neon/Supabase style URLs and make them asyncpg-friendly (as ezina-connect does)."""
    connect_args: dict = {}
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        url = "postgresql+asyncpg://" + url[len("postgresql://"):]
    if url.startswith("postgresql+asyncpg://"):
        parsed = urlparse(url)
        query = dict(parse_qsl(parsed.query))
        sslmode = query.pop("sslmode", None)
        rootcert = query.pop("sslrootcert", None)
        query.pop("channel_binding", None)
        if sslmode and sslmode != "disable":
            # Always verified. sslrootcert: a CA bundle to trust instead of the system's (AWS RDS: global-bundle.pem).
            connect_args["ssl"] = ssl.create_default_context(cafile=rootcert) if rootcert else True
        connect_args["statement_cache_size"] = 0  # PgBouncer transaction pooling (Supabase / Neon pooled URLs)
        url = urlunparse(parsed._replace(query=urlencode(query)))
    return url, connect_args


class Database:
    def __init__(self, url: str):
        resolved, connect_args = normalize_database_url(url)
        kwargs: dict = {"connect_args": connect_args}
        if resolved.startswith("postgresql"):
            kwargs.update(pool_size=5, max_overflow=5, pool_pre_ping=True)
        self.engine: AsyncEngine = create_async_engine(resolved, **kwargs)
        self.sessionmaker = async_sessionmaker(self.engine, expire_on_commit=False)

    async def dispose(self) -> None:
        await self.engine.dispose()

    async def ping(self) -> bool:
        async with self.engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return True
