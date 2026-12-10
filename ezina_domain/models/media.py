from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, DateTime, Index, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from ezina_domain.database import Base, UUIDPk, utcnow


class Media(UUIDPk, Base):
    """Stored files: crop photos and organisation registration certificates.

    ID documents and selfies are NOT here: they live in identity_documents, in the separate private identity storage.
    A crop photo sent during crop registration belongs to the farmer until the crop is submitted, then to the crop.
    """

    __tablename__ = "media"
    __table_args__ = (
        CheckConstraint("owner_type IN ('farmer','crop')", name="ck_media_owner_type"),
        CheckConstraint("purpose IN ('crop_photo','org_certificate')", name="ck_media_purpose"),
        Index("ix_media_owner", "owner_type", "owner_id"),
    )

    storage_key: Mapped[str] = mapped_column(String(500))
    mime_type: Mapped[str] = mapped_column(String(100))
    size: Mapped[int] = mapped_column(BigInteger)
    owner_type: Mapped[str] = mapped_column(String(10))
    owner_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    purpose: Mapped[str] = mapped_column(String(20), index=True)
    wa_media_id: Mapped[str | None] = mapped_column(String(100), index=True)
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
