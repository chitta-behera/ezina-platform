from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from ezina_domain.database import Base, JSONType, TimestampMixin, UUIDPk, utcnow


class ReviewNotification(UUIDPk, TimestampMixin, Base):
    """Outbox of WhatsApp notifications for Ops review decisions.

    ezina-core writes one row in the same transaction as the decision (status `pending`); ezina-connect's notifier
    claims due rows (FOR UPDATE SKIP LOCKED), builds the WhatsApp message / template and sends it, retrying with
    backoff. Statuses: pending -> sent | skipped (nothing to send, e.g. opted out) | failed (gave up or can't be sent).
    """

    __tablename__ = "review_notifications"
    __table_args__ = (
        CheckConstraint("entity_type IN ('farmer','crop')", name="ck_review_notifications_entity_type"),
        CheckConstraint("action IN ('approve','reject','request_info')", name="ck_review_notifications_action"),
        CheckConstraint("status IN ('pending','sent','skipped','failed')", name="ck_review_notifications_status"),
        Index("ix_review_notifications_due", "status", "next_attempt_at"),
        Index("ix_review_notifications_entity", "entity_type", "entity_id"),
    )

    review_action_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("review_actions.id", ondelete="SET NULL"), unique=True
    )
    entity_type: Mapped[str] = mapped_column(String(10))
    entity_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    action: Mapped[str] = mapped_column(String(20))
    note: Mapped[str | None] = mapped_column(Text)
    requested_fields: Mapped[list | None] = mapped_column(JSONType)
    status: Mapped[str] = mapped_column(String(10), default="pending")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_error: Mapped[str | None] = mapped_column(Text)
    result: Mapped[str | None] = mapped_column(String(60))  # e.g. sent:interactive, sent:template, skipped:opted_out
    message_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)  # the messages row of the last attempt
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
