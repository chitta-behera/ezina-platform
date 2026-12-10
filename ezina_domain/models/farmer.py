from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, Float, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from ezina_domain.database import Base, JSONType, TimestampMixin, UUIDPk

FARMER_STATUSES = "('in_progress','pending_review','needs_info','approved','rejected')"
FARMER_TYPES = "('individual','group','cooperative','commercial','other')"


class Farmer(UUIDPk, TimestampMixin, Base):
    """A farmer (person or organisation applicant), created when consent is given. One per WhatsApp number."""

    __tablename__ = "farmers"
    __table_args__ = (
        CheckConstraint(f"status IN {FARMER_STATUSES}", name="ck_farmers_status"),
        CheckConstraint(f"farmer_type IS NULL OR farmer_type IN {FARMER_TYPES}", name="ck_farmers_farmer_type"),
        CheckConstraint(
            "id_document_status IN ('NOT_PROVIDED','RECEIVED','NEEDS_HELP','DEFERRED')",
            name="ck_farmers_id_document_status",
        ),
        CheckConstraint(
            "selfie_status IN ('NOT_PROVIDED','RECEIVED','NEEDS_HELP','DEFERRED')",
            name="ck_farmers_selfie_status",
        ),
    )

    wa_id: Mapped[str] = mapped_column(String(32), unique=True, index=True)  # phone, E.164
    profile_name: Mapped[str | None] = mapped_column(String(200))

    # profile
    full_name: Mapped[str | None] = mapped_column(String(200))
    farmer_type: Mapped[str | None] = mapped_column(String(20))
    farmer_type_other: Mapped[str | None] = mapped_column(String(200))
    language: Mapped[str] = mapped_column(String(10), default="en", server_default="en")
    # ISO 3166-1 alpha-2, derived from the WhatsApp number's calling code (+254 -> KE); None if the code is unknown
    country: Mapped[str | None] = mapped_column(String(2))
    # the farmer's address (where they live, not where they farm): typed, or from a WhatsApp location pin
    address_text: Mapped[str | None] = mapped_column(String(300))
    address_lat: Mapped[float | None] = mapped_column(Float)
    address_lng: Mapped[float | None] = mapped_column(Float)

    # consent
    consent_given: Mapped[bool] = mapped_column(Boolean, default=False)
    consent_text_version: Mapped[str | None] = mapped_column(String(20))
    consent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # status and review
    status: Mapped[str] = mapped_column(String(20), default="in_progress", server_default="in_progress", index=True)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_note: Mapped[str | None] = mapped_column(Text)
    review_requested_fields: Mapped[list | None] = mapped_column(JSONType)  # needs_info: field groups to update
    reviewed_by: Mapped[str | None] = mapped_column(String(200))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # identity evidence (the images and full check results live in identity_documents)
    id_document_status: Mapped[str] = mapped_column(
        String(20), default="NOT_PROVIDED", server_default="NOT_PROVIDED", index=True
    )
    selfie_status: Mapped[str] = mapped_column(
        String(20), default="NOT_PROVIDED", server_default="NOT_PROVIDED", index=True
    )
    # verification summary for the Ops review, copied from identity_documents on every submission (advisory only)
    name_match_status: Mapped[str | None] = mapped_column(String(10))
    name_match_score: Mapped[float | None] = mapped_column(Numeric(5, 2))
    id_extracted_name: Mapped[str | None] = mapped_column(Text)  # sensitive: admin detail only, never logged
    face_match_status: Mapped[str | None] = mapped_column(String(16))
    face_match_score: Mapped[float | None] = mapped_column(Numeric(7, 3))  # face similarity 0-100
    verification_provider_ref: Mapped[str | None] = mapped_column(String(200))
    verification_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    opted_out: Mapped[bool] = mapped_column(Boolean, default=False)
    opted_out_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # data-deletion support
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    anonymized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
