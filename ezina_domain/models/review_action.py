from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, Index, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from ezina_domain.database import Base, JSONType, UUIDPk, utcnow


class ReviewActionLog(UUIDPk, Base):
    """Audit log of Ops review decisions on farmers and crops (append-only)."""

    __tablename__ = "review_actions"
    __table_args__ = (
        CheckConstraint("entity_type IN ('farmer','crop','buying_request')", name="ck_review_actions_entity_type"),
        CheckConstraint("action IN ('approve','reject','request_info')", name="ck_review_actions_action"),
        Index("ix_review_actions_entity", "entity_type", "entity_id"),
    )

    entity_type: Mapped[str] = mapped_column(String(20))
    entity_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    action: Mapped[str] = mapped_column(String(20))
    note: Mapped[str | None] = mapped_column(Text)
    requested_fields: Mapped[list | None] = mapped_column(JSONType)  # request_info only
    ops_user_id: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
