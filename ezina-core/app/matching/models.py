"""Matching tables (ezina-core's metadata): matches and their audit, editable settings (+ audit), the trigger queue,
and the job bookkeeping shared by every background job (runs and locks)."""
from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base, TimestampMixin, UUIDPk, utcnow
from ezina_domain.database import JSONType
from ezina_domain.models import CropRegistration, Farmer


class MatchStatus(StrEnum):
    SUGGESTED = "suggested"
    OPS_APPROVED = "ops_approved"
    NOTIFIED = "notified"
    FARMER_INTERESTED = "farmer_interested"
    BUYER_INTERESTED = "buyer_interested"
    BOTH_INTERESTED = "both_interested"
    CONNECTED = "connected"
    OPS_REJECTED = "ops_rejected"
    DECLINED = "declined"
    INVALIDATED = "invalidated"
    EXPIRED = "expired"


OPEN = {MatchStatus.SUGGESTED, MatchStatus.OPS_APPROVED, MatchStatus.NOTIFIED, MatchStatus.FARMER_INTERESTED,
        MatchStatus.BUYER_INTERESTED, MatchStatus.BOTH_INTERESTED}
REVIVABLE = {MatchStatus.INVALIDATED, MatchStatus.EXPIRED}  # back to suggested when the pair is eligible again
SHOWN_TO_PARTIES = {MatchStatus.NOTIFIED, MatchStatus.FARMER_INTERESTED, MatchStatus.BUYER_INTERESTED,
                    MatchStatus.BOTH_INTERESTED, MatchStatus.CONNECTED, MatchStatus.DECLINED}


def _in(values) -> str:
    return "(" + ",".join(f"'{v}'" for v in values) + ")"


class Match(UUIDPk, TimestampMixin, Base):
    __tablename__ = "matches"
    __table_args__ = (
        UniqueConstraint("crop_registration_id", "buying_request_id", name="uq_matches_pair"),
        CheckConstraint(f"status IN {_in(MatchStatus)}", name="ck_matches_status"),
        CheckConstraint("score >= 0 AND score <= 100", name="ck_matches_score"),
        CheckConstraint("farmer_response IS NULL OR farmer_response IN ('interested','not_interested')",
                        name="ck_matches_farmer_response"),
        CheckConstraint("buyer_response IS NULL OR buyer_response IN ('interested','not_interested')",
                        name="ck_matches_buyer_response"),
        Index("ix_matches_status_score", "status", "score"),
        Index("ix_matches_request", "buying_request_id"),
        Index("ix_matches_farmer", "farmer_id"),
        Index("ix_matches_buyer", "buyer_id"),
    )

    crop_registration_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey(CropRegistration.id, ondelete="CASCADE"))
    buying_request_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("buying_requests.id", ondelete="CASCADE"))
    farmer_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey(Farmer.id, ondelete="CASCADE"))
    buyer_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"))
    crop_id: Mapped[str] = mapped_column(String(50), index=True)
    country: Mapped[str | None] = mapped_column(String(2))
    farm_area_id: Mapped[str | None] = mapped_column(String(20))  # resolved farm location (district / county)

    score: Mapped[int] = mapped_column(Integer)
    score_breakdown: Mapped[dict] = mapped_column(JSONType, default=dict)
    reasons: Mapped[list] = mapped_column(JSONType, default=list)
    flags: Mapped[list] = mapped_column(JSONType, default=list)
    status: Mapped[str] = mapped_column(String(20), default=MatchStatus.SUGGESTED.value)
    status_reason: Mapped[str | None] = mapped_column(Text)
    declined_by: Mapped[str | None] = mapped_column(String(10))  # farmer | buyer

    # what was matched (versions, quantities, dates), to see later what changed
    crop_version: Mapped[int] = mapped_column(Integer)
    request_version: Mapped[int] = mapped_column(Integer)
    snapshot: Mapped[dict] = mapped_column(JSONType, default=dict)

    ops_reviewed_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    ops_reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ops_note: Mapped[str | None] = mapped_column(Text)
    notified_farmer_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    notified_buyer_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    buyer_digest_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    farmer_response: Mapped[str | None] = mapped_column(String(20))
    farmer_responded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    buyer_response: Mapped[str | None] = mapped_column(String(20))
    buyer_responded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    connected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_scored_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)

    __mapper_args__ = {"version_id_col": version}


class MatchEvent(UUIDPk, Base):
    """Audit: every status change and note (who: system / ops / farmer / buyer)."""
    __tablename__ = "match_events"
    __table_args__ = (CheckConstraint("actor IN ('system','ops','farmer','buyer')", name="ck_match_events_actor"),)

    match_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("matches.id", ondelete="CASCADE"), index=True)
    event: Mapped[str] = mapped_column(String(30))  # created, rescored, approve, reject, note, notified, ...
    from_status: Mapped[str | None] = mapped_column(String(20))
    to_status: Mapped[str | None] = mapped_column(String(20))
    actor: Mapped[str] = mapped_column(String(10))
    actor_id: Mapped[str | None] = mapped_column(String(64))  # user id (ops / buyer) or farmer id
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class MatchingConfig(Base):
    """Overrides of the defaults in app/matching/config.py (one row per key; matching and price settings)."""
    __tablename__ = "matching_config"

    key: Mapped[str] = mapped_column(String(50), primary_key=True)
    value: Mapped[dict | list | int | float | bool | str] = mapped_column(JSONType)
    updated_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class ConfigChange(UUIDPk, Base):
    """Audit of every settings change."""
    __tablename__ = "config_changes"

    key: Mapped[str] = mapped_column(String(50), index=True)
    old_value: Mapped[dict | list | int | float | bool | str | None] = mapped_column(JSONType)
    new_value: Mapped[dict | list | int | float | bool | str | None] = mapped_column(JSONType)
    changed_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class MatchTrigger(UUIDPk, Base):
    """Queue: "match this record now", written in the transaction that made it eligible (approval, resume, ...)
    and processed by the matching job, never inside the request."""
    __tablename__ = "match_triggers"
    __table_args__ = (
        CheckConstraint("entity_type IN ('crop','request','farmer','buyer')", name="ck_match_triggers_entity"),
        Index("ix_match_triggers_due", "processed_at", "created_at"),
    )

    entity_type: Mapped[str] = mapped_column(String(10))
    entity_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    reason: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(Text)


class JobRun(UUIDPk, Base):
    """One row per background job run: timing, counts and errors (shown to Ops)."""
    __tablename__ = "job_runs"
    __table_args__ = (Index("ix_job_runs_job_started", "job", "started_at"),)

    job: Mapped[str] = mapped_column(String(40))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(10), default="running")  # running | ok | failed | skipped
    counts: Mapped[dict] = mapped_column(JSONType, default=dict)
    error: Mapped[str | None] = mapped_column(Text)
    params: Mapped[dict] = mapped_column(JSONType, default=dict)


class JobLock(Base):
    """A lease per job so that one job never runs twice at the same time (also across instances and behind
    PgBouncer, where session advisory locks are not reliable)."""
    __tablename__ = "job_locks"

    name: Mapped[str] = mapped_column(String(40), primary_key=True)
    holder: Mapped[str | None] = mapped_column(String(64))
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


MATCHING_TABLES = {"matches", "match_events", "matching_config", "config_changes", "match_triggers", "job_runs",
                   "job_locks"}
