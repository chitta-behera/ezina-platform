from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Boolean, CheckConstraint, Date, DateTime, Index, Integer, Numeric, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base, UUIDPk, utcnow
from ezina_domain.database import JSONType

SOURCES = ("offers", "deals", "market")


class PriceObservation(UUIDPk, Base):
    """One normalised price (per kg, in the country's currency). Offers are rebuilt from buying requests for each
    week a request was live; market rows come from imports; deals from orders (later)."""
    __tablename__ = "price_observations"
    __table_args__ = (
        CheckConstraint("source IN ('offers','deals','market')", name="ck_price_observations_source"),
        CheckConstraint("price_per_kg > 0", name="ck_price_observations_price"),
        Index("ix_price_observations_lookup", "country", "crop_id", "observed_at"),
        Index("ix_price_observations_source_ref", "source", "source_ref_id"),
    )

    source: Mapped[str] = mapped_column(String(10))
    source_ref_id: Mapped[str] = mapped_column(String(80))  # request id / import id:row / deal id
    country: Mapped[str] = mapped_column(String(2))
    crop_id: Mapped[str] = mapped_column(String(50))
    variety_id: Mapped[str | None] = mapped_column(String(80))
    grade: Mapped[str] = mapped_column(String(30), default="any")
    admin_area_id: Mapped[str | None] = mapped_column(String(20))
    market_text: Mapped[str | None] = mapped_column(String(120))
    price_per_kg: Mapped[Decimal] = mapped_column(Numeric(14, 4))
    currency: Mapped[str] = mapped_column(String(3))
    observed_at: Mapped[date] = mapped_column(Date)
    buyer_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)  # offers only; never exposed
    import_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class PriceStat(UUIDPk, Base):
    __tablename__ = "price_stats"
    __table_args__ = (
        UniqueConstraint("country", "crop_id", "grade", "area_key", "period_type", "period_start", "source",
                         name="uq_price_stats_group"),
        CheckConstraint("period_type IN ('week','month')", name="ck_price_stats_period"),
        CheckConstraint("source IN ('offers','deals','market','combined')", name="ck_price_stats_source"),
        Index("ix_price_stats_lookup", "country", "crop_id", "area_key", "period_type", "period_start"),
    )

    country: Mapped[str] = mapped_column(String(2))
    crop_id: Mapped[str] = mapped_column(String(50))
    grade: Mapped[str] = mapped_column(String(30))  # 'any' = all grades together
    area_key: Mapped[str] = mapped_column(String(20))  # admin area id, or '*' for the whole country
    area_level: Mapped[int] = mapped_column(Integer)  # 0 = country, 1, 2
    period_type: Mapped[str] = mapped_column(String(5))
    period_start: Mapped[date] = mapped_column(Date)
    source: Mapped[str] = mapped_column(String(10))
    currency: Mapped[str] = mapped_column(String(3))
    median: Mapped[Decimal] = mapped_column(Numeric(14, 4))
    p25: Mapped[Decimal] = mapped_column(Numeric(14, 4))
    p75: Mapped[Decimal] = mapped_column(Numeric(14, 4))
    min: Mapped[Decimal] = mapped_column(Numeric(14, 4))
    max: Mapped[Decimal] = mapped_column(Numeric(14, 4))
    n_obs: Mapped[int] = mapped_column(Integer)
    n_buyers: Mapped[int] = mapped_column(Integer, default=0)
    source_counts: Mapped[dict] = mapped_column(JSONType, default=dict)
    change_pct: Mapped[Decimal | None] = mapped_column(Numeric(8, 2))
    published: Mapped[bool] = mapped_column(Boolean, default=False)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class MarketDataImport(UUIDPk, Base):
    __tablename__ = "market_data_imports"

    filename: Mapped[str] = mapped_column(String(200))
    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    rows_total: Mapped[int] = mapped_column(Integer, default=0)
    rows_imported: Mapped[int] = mapped_column(Integer, default=0)
    errors: Mapped[list] = mapped_column(JSONType, default=list)  # [{row, field, message}]
    status: Mapped[str] = mapped_column(String(10), default="done")  # done | failed | deleted
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


PRICE_TABLES = {"price_observations", "price_stats", "market_data_imports"}
