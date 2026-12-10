from __future__ import annotations

from sqlalchemy import Boolean, CheckConstraint, Float, ForeignKey, Index, Integer, String, true
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from ezina_domain.database import JSONType


class AdminArea(Base):
    """Level 1 = county / district / state; level 2 = sub-county / town (parent is a level-1 area).
    Ids are stable codes, e.g. KE-32 (Nakuru), KE-32-02 (Njoro)."""

    __tablename__ = "admin_areas"
    __table_args__ = (
        CheckConstraint("level IN (1, 2)", name="ck_admin_areas_level"),
        Index("ix_admin_areas_country_level", "country", "level"),
    )

    id: Mapped[str] = mapped_column(String(20), primary_key=True)
    country: Mapped[str] = mapped_column(String(2))
    level: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(20))  # county | sub_county | district | town | state
    parent_id: Mapped[str | None] = mapped_column(String(20), ForeignKey("admin_areas.id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    aliases: Mapped[list] = mapped_column(JSONType, default=list)
    lat: Mapped[float | None] = mapped_column(Float)
    lng: Mapped[float | None] = mapped_column(Float)
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
