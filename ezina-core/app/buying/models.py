"""Tables for buying requests, their reference data and the notification event outbox (ezina-core's own tables).

Foreign keys to the shared crop tables (`crops`, `crop_varieties`, metadata of `ezina_domain`) are given as Column
objects, so they work across the two metadatas.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    Uuid,
    false,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base, TimestampMixin, UUIDPk, utcnow
from ezina_domain.database import JSONType
from ezina_domain.models import Crop, CropVariety


class RequestStatus(StrEnum):
    DRAFT = "draft"
    PENDING_REVIEW = "pending_review"
    NEEDS_INFO = "needs_info"
    ACTIVE = "active"
    PAUSED = "paused"
    REJECTED = "rejected"
    CANCELLED = "cancelled"
    EXPIRED = "expired"


class Frequency(StrEnum):
    ONE_TIME = "one_time"
    WEEKLY = "weekly"
    MONTHLY = "monthly"


class Unit(StrEnum):  # quantity and price units
    KG = "kg"
    TONNE = "tonne"
    BAG = "bag"
    CRATE = "crate"


class Fulfilment(StrEnum):
    BUYER_COLLECTS = "buyer_collects"
    FARMER_DELIVERS = "farmer_delivers"


class PaymentTerms(StrEnum):
    ON_DELIVERY = "on_delivery"  # on collection / delivery
    WITHIN_3_DAYS = "within_3_days"
    WITHIN_7_DAYS = "within_7_days"
    WITHIN_14_DAYS = "within_14_days"
    WITHIN_30_DAYS = "within_30_days"
    OTHER = "other"


class PaymentMethod(StrEnum):
    BANK_TRANSFER = "bank_transfer"
    MOBILE_MONEY = "mobile_money"
    CASH = "cash"


def _in(enum) -> str:
    return "(" + ",".join(f"'{e.value}'" for e in enum) + ")"


QTY = Numeric(16, 3)
MONEY = Numeric(14, 2)
PER_KG = Numeric(16, 4)


class Country(Base):
    """Per-country settings for buyers: currency (shown, never typed by the buyer) and the time zone used for
    expiry. Copied from ezina_domain/config/countries.yaml (migration core_0006 and every ezina-core start:
    app/countries.py); `active` is kept here."""
    __tablename__ = "countries"

    code: Mapped[str] = mapped_column(String(2), primary_key=True)  # ISO 3166-1 alpha-2
    name: Mapped[str] = mapped_column(String(100))
    currency: Mapped[str] = mapped_column(String(3))  # ISO 4217
    currency_symbol: Mapped[str] = mapped_column(String(8))
    timezone: Mapped[str] = mapped_column(String(64))  # IANA, e.g. Africa/Nairobi
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    sort_order: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # lists and dropdowns


class Grade(Base):
    """Grade / quality standard choices. `crop_id` empty = for every crop (per-crop definitions come later)."""
    __tablename__ = "grades"

    code: Mapped[str] = mapped_column(String(30), primary_key=True)
    label: Mapped[str] = mapped_column(String(100))
    description: Mapped[str | None] = mapped_column(Text)
    crop_id: Mapped[str | None] = mapped_column(String(50), ForeignKey(Crop.id, ondelete="CASCADE"))
    requires_text: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())  # "Other (specify)"
    sort_order: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())


class BuyingRequest(UUIDPk, TimestampMixin, Base):
    __tablename__ = "buying_requests"
    __table_args__ = (
        CheckConstraint(f"status IN {_in(RequestStatus)}", name="ck_buying_requests_status"),
        CheckConstraint(f"frequency IS NULL OR frequency IN {_in(Frequency)}", name="ck_buying_requests_frequency"),
        CheckConstraint(f"qty_unit IS NULL OR qty_unit IN {_in(Unit)}", name="ck_buying_requests_qty_unit"),
        CheckConstraint(f"price_unit IS NULL OR price_unit IN {_in(Unit)}", name="ck_buying_requests_price_unit"),
        CheckConstraint(f"fulfilment_mode IS NULL OR fulfilment_mode IN {_in(Fulfilment)}",
                        name="ck_buying_requests_fulfilment"),
        CheckConstraint(f"payment_terms IS NULL OR payment_terms IN {_in(PaymentTerms)}",
                        name="ck_buying_requests_payment_terms"),
        CheckConstraint("qty_min IS NULL OR qty_min > 0", name="ck_buying_requests_qty_min"),
        CheckConstraint("qty_min IS NULL OR qty_max IS NULL OR qty_max >= qty_min", name="ck_buying_requests_qty_range"),
        CheckConstraint("price_min IS NULL OR price_min > 0", name="ck_buying_requests_price_min"),
        CheckConstraint("price_min IS NULL OR price_max IS NULL OR price_max >= price_min",
                        name="ck_buying_requests_price_range"),
        CheckConstraint("kg_per_pack IS NULL OR kg_per_pack > 0", name="ck_buying_requests_kg_per_pack"),
        CheckConstraint("delivery_date_from IS NULL OR delivery_date_to IS NULL OR delivery_date_to >= delivery_date_from",
                        name="ck_buying_requests_delivery_window"),
        CheckConstraint("start_date IS NULL OR end_date IS NULL OR end_date > start_date",
                        name="ck_buying_requests_recurring_dates"),
        CheckConstraint("NOT (variety_any AND variety_id IS NOT NULL)", name="ck_buying_requests_variety"),
        CheckConstraint("version >= 1", name="ck_buying_requests_version"),
        Index("ix_buying_requests_status_expiry", "status", "expires_at"),
        Index("ix_buying_requests_buyer", "buyer_id", "status"),
    )

    buyer_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("buyers.user_id", ondelete="CASCADE"))
    country: Mapped[str] = mapped_column(String(2))  # the buyer's country when created (currency, time zone)
    crop_id: Mapped[str] = mapped_column(String(50), ForeignKey(Crop.id), index=True)
    # variety: one of a variety, "any variety", or a typed one
    variety_id: Mapped[str | None] = mapped_column(String(80), ForeignKey(CropVariety.id, ondelete="SET NULL"))
    variety_any: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    variety_other_text: Mapped[str | None] = mapped_column(String(200))
    # grade
    grade_code: Mapped[str | None] = mapped_column(String(30), ForeignKey("grades.code"))
    grade_other_text: Mapped[str | None] = mapped_column(String(200))
    quality_spec_text: Mapped[str | None] = mapped_column(Text)
    # quantity (per delivery for weekly / monthly requests)
    qty_min: Mapped[Decimal | None] = mapped_column(QTY)
    qty_max: Mapped[Decimal | None] = mapped_column(QTY)
    qty_unit: Mapped[str | None] = mapped_column(String(10))
    kg_per_pack: Mapped[Decimal | None] = mapped_column(Numeric(10, 3))  # bags / crates (quantity or price)
    min_qty_kg: Mapped[Decimal | None] = mapped_column(QTY)
    max_qty_kg: Mapped[Decimal | None] = mapped_column(QTY)
    # price offer
    currency: Mapped[str] = mapped_column(String(3))
    price_min: Mapped[Decimal | None] = mapped_column(MONEY)
    price_max: Mapped[Decimal | None] = mapped_column(MONEY)
    price_unit: Mapped[str | None] = mapped_column(String(10))
    price_min_per_kg: Mapped[Decimal | None] = mapped_column(PER_KG)
    price_max_per_kg: Mapped[Decimal | None] = mapped_column(PER_KG)
    # frequency and dates (one-time: delivery date or window; weekly / monthly: start and end)
    frequency: Mapped[str | None] = mapped_column(String(10))
    delivery_date_from: Mapped[date | None] = mapped_column(Date)
    delivery_date_to: Mapped[date | None] = mapped_column(Date)
    start_date: Mapped[date | None] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    preferred_delivery_day: Mapped[int | None] = mapped_column(Integer)  # weekly: 1 Mon..7 Sun; monthly: 1..31
    # fulfilment
    fulfilment_mode: Mapped[str | None] = mapped_column(String(20))
    delivery_address: Mapped[str | None] = mapped_column(Text)
    collection_notes: Mapped[str | None] = mapped_column(Text)
    # packaging and payment
    packaging_text: Mapped[str | None] = mapped_column(String(200))
    payment_terms: Mapped[str | None] = mapped_column(String(20))
    payment_terms_other: Mapped[str | None] = mapped_column(String(200))
    payment_methods: Mapped[list] = mapped_column(JSONType, default=list)
    # lifecycle
    status: Mapped[str] = mapped_column(String(20), default=RequestStatus.DRAFT.value)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expiry_warned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # "expires in 3 days" sent
    renewed_from_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("buying_requests.id", ondelete="SET NULL"))
    cancel_reason: Mapped[str | None] = mapped_column(Text)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # review
    review_note: Mapped[str | None] = mapped_column(Text)
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # optimistic locking: every UPDATE checks the version it read (SQLAlchemy raises StaleDataError otherwise)
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")

    __mapper_args__ = {"version_id_col": version}


class BuyingRequestLocation(UUIDPk, Base):
    """Sourcing locations: the text the buyer typed, and the admin area it resolves to (if any)."""
    __tablename__ = "buying_request_locations"

    buying_request_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("buying_requests.id", ondelete="CASCADE"), index=True)
    location_text: Mapped[str] = mapped_column(String(120))
    admin_area_id: Mapped[str | None] = mapped_column(String(20), ForeignKey("admin_areas.id"), index=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


class BuyingRequestHistory(UUIDPk, Base):
    """A snapshot of the request after every change (buyer edits, status changes, Ops decisions, expiry)."""
    __tablename__ = "buying_request_history"
    __table_args__ = (Index("ix_buying_request_history_request", "buying_request_id", "created_at"),)

    buying_request_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("buying_requests.id", ondelete="CASCADE"))
    version: Mapped[int] = mapped_column(Integer)
    change_type: Mapped[str] = mapped_column(String(20))  # create, edit, submit, pause, ..., approve, expire
    from_status: Mapped[str | None] = mapped_column(String(20))
    to_status: Mapped[str] = mapped_column(String(20))
    data_json: Mapped[dict] = mapped_column(JSONType)
    changed_by: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"))  # None: system
    actor: Mapped[str] = mapped_column(String(10))  # buyer | ops | system
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class NotificationEvent(UUIDPk, TimestampMixin, Base):
    """Outbox of events for the people involved (e.g. `buying_request.approved`). Written in the same transaction as
    the change; the dispatcher (app/notify) turns each into an email and retries failures. The business rules never
    format messages."""
    __tablename__ = "notification_events"
    __table_args__ = (
        CheckConstraint("status IN ('pending','sent','skipped','failed')", name="ck_notification_events_status"),
        Index("ix_notification_events_due", "status", "next_attempt_at"),
        Index("ix_notification_events_entity", "entity_type", "entity_id"),
    )

    event_type: Mapped[str] = mapped_column(String(60))
    entity_type: Mapped[str] = mapped_column(String(30))
    entity_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    recipient_user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"))
    payload: Mapped[dict] = mapped_column(JSONType, default=dict)
    dedupe_key: Mapped[str | None] = mapped_column(String(120), unique=True)  # e.g. one "expiring" per expiry
    status: Mapped[str] = mapped_column(String(10), default="pending")
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_error: Mapped[str | None] = mapped_column(Text)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


BUYING_TABLES = {"countries", "grades", "buying_requests", "buying_request_locations", "buying_request_history",
                 "notification_events"}
