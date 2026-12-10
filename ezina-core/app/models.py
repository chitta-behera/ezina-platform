"""ezina-core tables (accounts, sessions, buyers). They live in the shared database beside ezina-connect's tables;
names are chosen so they never clash (ezina-connect: farmers, media, review_actions, conversation_sessions, ...)."""
from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    Uuid,
    false,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base, TimestampMixin, UUIDPk, utcnow


class Role(StrEnum):
    ADMIN = "admin"
    OPERATION = "operation"
    BUYER = "buyer"


class TokenPurpose(StrEnum):
    VERIFY_EMAIL = "verify_email"
    INVITE = "invite"  # an operation user created by an admin sets a password
    RESET_PASSWORD = "reset_password"


class BuyerType(StrEnum):
    INDIVIDUAL_TRADER = "individual_trader"
    PROCESSOR = "processor"
    WHOLESALER = "wholesaler"
    RETAILER = "retailer"
    EXPORTER = "exporter"
    INSTITUTION = "institution"
    OTHER = "other"


class BuyerStatus(StrEnum):
    """Onboarding (profile, business) then: submitted -> verification_pending -> needs_information | verified |
    rejected; verified -> suspended -> verified. needs_information -> (buyer resubmits) submitted."""
    PROFILE = "profile"  # screen 1 not done
    BUSINESS = "business"  # screen 2 not done
    SUBMITTED = "submitted"
    VERIFICATION_PENDING = "verification_pending"
    NEEDS_INFORMATION = "needs_information"
    VERIFIED = "verified"
    REJECTED = "rejected"
    SUSPENDED = "suspended"


class DocKind(StrEnum):
    REGISTRATION_CERTIFICATE = "registration_certificate"
    IDENTITY_EVIDENCE = "identity_evidence"


def _in(values) -> str:
    return "(" + ",".join(f"'{v.value}'" for v in values) + ")"


class User(UUIDPk, TimestampMixin, Base):
    __tablename__ = "users"
    __table_args__ = (CheckConstraint(f"role IN {_in(Role)}", name="ck_users_role"),)

    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)  # stored lower-case
    first_name: Mapped[str] = mapped_column(String(100))
    last_name: Mapped[str] = mapped_column(String(100))
    role: Mapped[str] = mapped_column(String(20), index=True)
    password_hash: Mapped[str | None] = mapped_column(String(255))  # None: Google-only or invite not accepted yet
    google_sub: Mapped[str | None] = mapped_column(String(255), unique=True)
    email_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    terms_version: Mapped[str | None] = mapped_column(String(20))
    terms_accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    created_by: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"))
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    failed_logins: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class UserSession(UUIDPk, Base):
    """A signed-in browser. The cookie holds a random token; only its SHA-256 is stored."""
    __tablename__ = "user_sessions"

    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    user_agent: Mapped[str | None] = mapped_column(String(300))


class AuthToken(UUIDPk, Base):
    """One-time email links (verify email, invite, reset password). Only the SHA-256 of the token is stored."""
    __tablename__ = "auth_tokens"
    __table_args__ = (CheckConstraint(f"purpose IN {_in(TokenPurpose)}", name="ck_auth_tokens_purpose"),)

    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    purpose: Mapped[str] = mapped_column(String(20))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Buyer(TimestampMixin, Base):
    """The buyer profile and business details of a buyer user (1:1)."""
    __tablename__ = "buyers"
    __table_args__ = (
        CheckConstraint(f"status IN {_in(BuyerStatus)}", name="ck_buyers_status"),
        CheckConstraint(f"buyer_type IS NULL OR buyer_type IN {_in(BuyerType)}", name="ck_buyers_buyer_type"),
        CheckConstraint("years_in_operation IS NULL OR years_in_operation >= 0", name="ck_buyers_years"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    status: Mapped[str] = mapped_column(String(30), default=BuyerStatus.PROFILE.value, index=True)
    # screen 1: buyer profile
    phone: Mapped[str | None] = mapped_column(String(20))  # E.164
    phone_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # OTP: later
    buyer_type: Mapped[str | None] = mapped_column(String(30))
    buyer_type_other: Mapped[str | None] = mapped_column(String(200))
    company_name: Mapped[str | None] = mapped_column(String(200))
    # screen 2: business details (not for individual traders, who send identity evidence only)
    registration_number: Mapped[str | None] = mapped_column(String(100))
    legal_name: Mapped[str | None] = mapped_column(String(200))
    tax_id: Mapped[str | None] = mapped_column(String(100))
    business_address: Mapped[str | None] = mapped_column(Text)
    website: Mapped[str | None] = mapped_column(String(300))
    years_in_operation: Mapped[int | None] = mapped_column(Integer)
    contact_person: Mapped[str | None] = mapped_column(String(200))
    contact_designation: Mapped[str | None] = mapped_column(String(200))
    # review
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status_note: Mapped[str | None] = mapped_column(Text)  # shown to the buyer (needs information / rejected)
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    country: Mapped[str | None] = mapped_column(String(2))  # from the phone's calling code (buying requests)
    # matching: show the company name to farmers (otherwise "Verified buyer")
    show_company_to_farmers: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())


class BuyerDocument(UUIDPk, Base):
    __tablename__ = "buyer_documents"
    __table_args__ = (CheckConstraint(f"kind IN {_in(DocKind)}", name="ck_buyer_documents_kind"),)

    buyer_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("buyers.user_id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(30))
    storage_key: Mapped[str] = mapped_column(String(300))
    mime_type: Mapped[str] = mapped_column(String(50))  # read from the bytes
    size: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    original_name: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # replaced


class BuyerReviewAction(UUIDPk, Base):
    """Audit log of buyer status changes by staff (and the buyer's own submissions)."""
    __tablename__ = "buyer_review_actions"
    __table_args__ = (Index("ix_buyer_review_actions_buyer", "buyer_id", "created_at"),)

    buyer_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("buyers.user_id", ondelete="CASCADE"))
    from_status: Mapped[str | None] = mapped_column(String(30))
    to_status: Mapped[str] = mapped_column(String(30))
    note: Mapped[str | None] = mapped_column(Text)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


CORE_TABLES = {"users", "user_sessions", "auth_tokens", "buyers", "buyer_documents", "buyer_review_actions"}

from app.buying.models import BUYING_TABLES  # noqa: E402  (registers the buying-request tables on Base)

from app.geo.models import AdminArea  # noqa: E402, F401 (registers the model)
from app.matching.models import MATCHING_TABLES  # noqa: E402
from app.prices.models import PRICE_TABLES  # noqa: E402

CORE_TABLES |= BUYING_TABLES | MATCHING_TABLES | PRICE_TABLES | {"admin_areas"}
