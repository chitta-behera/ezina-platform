from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from ezina_domain.database import Base, JSONType, TimestampMixin, UUIDPk


class ConversationSession(UUIDPk, TimestampMixin, Base):
    """Conversation state per WhatsApp number. Exists before any farmer record (consent is asked first)."""

    __tablename__ = "conversation_sessions"

    phone: Mapped[str] = mapped_column(String(32), unique=True, index=True)  # E.164, same as messages.wa_id
    farmer_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("farmers.id", ondelete="SET NULL"), index=True
    )
    current_flow: Mapped[str | None] = mapped_column(String(40))  # app.enums.Flow
    current_step: Mapped[str | None] = mapped_column(String(40), index=True)  # app.enums.Step
    answers: Mapped[dict] = mapped_column(JSONType, default=dict)  # partial answers of the current flow
    editing_entity_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)  # crop being edited
    resume_step: Mapped[str | None] = mapped_column(String(40))  # step to restore after a human handoff
    language: Mapped[str | None] = mapped_column(String(10))
    last_inbound_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    last_activity_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    last_processed_wa_ts: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    handoff: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    handoff_reason: Mapped[str | None] = mapped_column(Text)
    handoff_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
