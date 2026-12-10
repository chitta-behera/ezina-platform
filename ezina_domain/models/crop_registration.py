from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import Boolean, CheckConstraint, Date, DateTime, Float, ForeignKey, Integer, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from ezina_domain.database import Base, JSONType, TimestampMixin, UUIDPk, utcnow

CROP_STATUSES = "('draft','pending_review','needs_info','approved','rejected')"


class CropRegistration(UUIDPk, TimestampMixin, Base):
    """One crop a farmer grows (many per farmer). Raw values as given, plus normalised hectares and kg."""

    __tablename__ = "crop_registrations"
    __table_args__ = (
        CheckConstraint(f"status IN {CROP_STATUSES}", name="ck_crop_registrations_status"),
        CheckConstraint("area_unit IN ('acre','hectare')", name="ck_crop_registrations_area_unit"),
        CheckConstraint("area_value > 0 AND area_hectares > 0", name="ck_crop_registrations_area_positive"),
        CheckConstraint(
            "variety_type IS NULL OR variety_type IN ('hybrid','improved','local')",
            name="ck_crop_registrations_variety_type",
        ),
        CheckConstraint("expected_qty_unit IN ('kg','bag','tonne')", name="ck_crop_registrations_qty_unit"),
        CheckConstraint(
            "expected_qty_unit <> 'bag' OR kg_per_bag > 0", name="ck_crop_registrations_kg_per_bag"
        ),
        CheckConstraint("expected_qty_kg > 0 AND sale_qty_kg >= 0", name="ck_crop_registrations_qty_positive"),
        CheckConstraint("sale_qty_kg <= expected_qty_kg", name="ck_crop_registrations_sale_le_expected"),
        CheckConstraint(
            "expected_harvest_month >= planting_month", name="ck_crop_registrations_harvest_after_planting"
        ),
    )

    farmer_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("farmers.id", ondelete="CASCADE"), index=True)
    crop_id: Mapped[str] = mapped_column(String(50), ForeignKey("crops.id"), index=True)

    # farm location (WhatsApp location pin; optional)
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)
    location_accuracy: Mapped[float | None] = mapped_column(Float)  # metres; WhatsApp does not send it today

    area_value: Mapped[float] = mapped_column(Float)
    area_unit: Mapped[str] = mapped_column(String(10))
    area_hectares: Mapped[float] = mapped_column(Float)

    variety_type: Mapped[str | None] = mapped_column(String(20))
    variety_id: Mapped[str | None] = mapped_column(String(80), ForeignKey("crop_varieties.id"))
    variety_other_text: Mapped[str | None] = mapped_column(String(200))
    variety_unknown: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")

    planting_month: Mapped[date] = mapped_column(Date)  # first day of the month
    expected_harvest_month: Mapped[date] = mapped_column(Date, index=True)  # first day of the month

    expected_qty_value: Mapped[float] = mapped_column(Float)
    expected_qty_unit: Mapped[str] = mapped_column(String(10))
    kg_per_bag: Mapped[float | None] = mapped_column(Float)
    expected_qty_kg: Mapped[float] = mapped_column(Float)
    sale_qty_value: Mapped[float] = mapped_column(Float)  # in expected_qty_unit
    sale_qty_kg: Mapped[float] = mapped_column(Float)

    status: Mapped[str] = mapped_column(String(20), default="pending_review", index=True)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_note: Mapped[str | None] = mapped_column(Text)
    review_requested_fields: Mapped[list | None] = mapped_column(JSONType)  # needs_info: field groups to update
    reviewed_by: Mapped[str | None] = mapped_column(String(200))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)


class CropRegistrationHistory(UUIDPk, Base):
    """A snapshot of a crop registration on every submit, edit and delete (append-only)."""

    __tablename__ = "crop_registration_history"
    __table_args__ = (
        CheckConstraint("change_type IN ('submit','edit','delete')", name="ck_crop_registration_history_type"),
    )

    crop_registration_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("crop_registrations.id", ondelete="CASCADE"), index=True
    )
    version: Mapped[int] = mapped_column(Integer)
    data_json: Mapped[dict] = mapped_column(JSONType)
    changed_by: Mapped[str] = mapped_column(String(200))  # "farmer" or "ops:<user>"
    change_type: Mapped[str] = mapped_column(String(10))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
