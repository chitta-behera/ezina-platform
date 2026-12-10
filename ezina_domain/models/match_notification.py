from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from ezina_domain.database import Base, JSONType, TimestampMixin, UUIDPk, utcnow


class FarmerMatchNotification(UUIDPk, TimestampMixin, Base):
    """Outbox of WhatsApp messages to farmers about buyer matches.

    ezina-core writes a row (status `pending`) when Ops approve a match (`kind = match_found`) or connect both sides
    (`match_connected`); `payload` holds everything the message shows (already privacy-filtered by ezina-core).
    ezina-connect's notifier claims due rows (FOR UPDATE SKIP LOCKED), sends the message or template and records
    sent / skipped / failed; ezina-core sets `cancelled` when the match stops being valid before it is sent.
    """

    __tablename__ = "farmer_match_notifications"
    __table_args__ = (
        CheckConstraint("kind IN ('match_found','match_connected')", name="ck_farmer_match_notifications_kind"),
        CheckConstraint("status IN ('pending','sent','skipped','failed','cancelled')",
                        name="ck_farmer_match_notifications_status"),
        Index("ix_farmer_match_notifications_due", "status", "next_attempt_at"),
        Index("ix_farmer_match_notifications_farmer", "farmer_id", "created_at"),
    )

    farmer_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("farmers.id", ondelete="CASCADE"))
    match_id: Mapped[uuid.UUID] = mapped_column(Uuid, index=True)  # matches.id (an ezina-core table)
    crop_registration_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    kind: Mapped[str] = mapped_column(String(20))
    payload: Mapped[dict] = mapped_column(JSONType, default=dict)
    status: Mapped[str] = mapped_column(String(10), default="pending")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_error: Mapped[str | None] = mapped_column(Text)
    result: Mapped[str | None] = mapped_column(String(60))
    message_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
