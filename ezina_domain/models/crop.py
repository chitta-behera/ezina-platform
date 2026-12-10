"""Crop master data (maintained in app/config/crops.yaml, synced into these tables at startup)."""
from __future__ import annotations

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from ezina_domain.database import Base, JSONType, TimestampMixin


class Crop(TimestampMixin, Base):
    __tablename__ = "crops"

    id: Mapped[str] = mapped_column(String(50), primary_key=True)  # stable slug, e.g. "maize"
    names_by_locale: Mapped[dict] = mapped_column(JSONType)  # {"en": "Maize", ...}; "en" is required
    aliases: Mapped[list] = mapped_column(JSONType, default=list)  # other names farmers type
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    sort_order: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


class CropVariety(TimestampMixin, Base):
    __tablename__ = "crop_varieties"
    __table_args__ = (
        CheckConstraint(
            "variety_type IS NULL OR variety_type IN ('hybrid','improved','local')", name="ck_crop_varieties_type"
        ),
    )

    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    crop_id: Mapped[str] = mapped_column(String(50), ForeignKey("crops.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    aliases: Mapped[list] = mapped_column(JSONType, default=list)
    variety_type: Mapped[str | None] = mapped_column(String(20))
    names_by_locale: Mapped[dict] = mapped_column(JSONType, default=dict)
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    sort_order: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
