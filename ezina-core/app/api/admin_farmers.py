"""Ops review of farmers (moved from ezina-connect's /api/admin). Admin and operation users; every route is checked
on the server. Paths and response fields are the same as before the move; new fields and filters are additions."""
from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, time, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import review as R
from app.container import Container
from app.deps import get_container, get_session, require_roles, same_origin
from app.models import Role, User
from app.ops_views import (
    Catalog,
    crop_row,
    farmer_row,
    file_link,
    iso,
    media_row,
    num,
    reviews,
)
from ezina_domain.enums import FarmerStatus, MediaOwner, ReviewAction, ReviewEntity
from ezina_domain.models import (
    ConversationSession,
    CropRegistration,
    Farmer,
    FarmerOrganization,
    IdentityDocument,
    Media,
    Message,
)
from ezina_domain.review_fields import CROP_FIELD_LABELS, FARMER_FIELD_LABELS

ops_staff = require_roles(Role.ADMIN, Role.OPERATION)
router = APIRouter(prefix="/api/admin", tags=["ops: farmers"], dependencies=[Depends(same_origin), Depends(ops_staff)])

FLAG = {"matched": ["MATCHED"], "partial": ["PARTIAL"], "mismatch": ["MISMATCH"],
        "error": ["ERROR", "NOT_FOUND", "NO_FACE_ID", "NO_FACE_SELFIE", "LIVENESS_FAILED"]}


class ReviewDecision(BaseModel):
    action: Literal["approve", "reject", "request_info"]
    note: str | None = Field(None, max_length=1000, description="Sent to the farmer. Required to reject or request info.")
    fields: list[str] | None = Field(None, description="request_info: the field groups the farmer must update")
    ops_user: str | None = Field(None, max_length=200, description="Ignored: the signed-in user is recorded")
    expected_updated_at: str | None = Field(
        None, description="updated_at of the record as the reviewer saw it; a newer record gives 409 conflict")


def review_error(e: R.ReviewError) -> HTTPException:
    return HTTPException(e.status_code, {"code": e.code, "message": str(e), "field": e.field})


def _day(d: date | None, end: bool = False) -> datetime | None:
    if d is None:
        return None
    return datetime.combine(d + timedelta(days=1) if end else d, time.min, tzinfo=UTC)


def _verification_filter(q, column, value: str | None):
    if not value:
        return q
    if value == "not_checked":
        return q.where(column.is_(None))
    return q.where(func.upper(column).in_(FLAG[value]))


@router.get("/review-fields")
async def review_fields():
    """The field groups Ops can ask a farmer or crop to update (request_info)."""
    return {"farmer": FARMER_FIELD_LABELS, "crop": CROP_FIELD_LABELS}


@router.get("/farmers/counts")
async def farmer_counts(session: AsyncSession = Depends(get_session)):
    """Farmers per status (not deleted), for the queue tabs; `all` is the total."""
    rows = (await session.execute(
        select(Farmer.status, func.count()).where(Farmer.deleted_at.is_(None)).group_by(Farmer.status)
    )).all()
    counts = {s.value: 0 for s in FarmerStatus} | {s: n for s, n in rows}
    return {**counts, "all": sum(counts.values())}


@router.get("/farmers")
async def list_farmers(
    status: FarmerStatus | None = None,
    name_match: Literal["matched", "partial", "mismatch", "error", "not_checked"] | None = None,
    face_match: Literal["matched", "partial", "mismatch", "error", "not_checked"] | None = None,
    flagged: bool = Query(False, description="only farmers whose name or face check is partial / mismatch"),
    farmer_type: str | None = Query(None, max_length=20),
    country: str | None = Query(None, min_length=2, max_length=2),
    submitted_from: date | None = None,
    submitted_to: date | None = None,
    q: str | None = Query(None, max_length=100, description="name or phone"),
    sort: Literal["submitted_at", "created_at", "full_name"] = "submitted_at",
    order: Literal["asc", "desc"] = "desc",
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_session),
):
    query = select(Farmer).where(Farmer.deleted_at.is_(None))
    if status:
        query = query.where(Farmer.status == status.value)
    query = _verification_filter(query, Farmer.name_match_status, name_match)
    query = _verification_filter(query, Farmer.face_match_status, face_match)
    if flagged:
        query = query.where(or_(func.upper(Farmer.name_match_status).in_(["PARTIAL", "MISMATCH"]),
                                func.upper(Farmer.face_match_status).in_(["PARTIAL", "MISMATCH"])))
    if farmer_type:
        query = query.where(Farmer.farmer_type == farmer_type)
    if country:
        query = query.where(Farmer.country == country.upper())
    if submitted_from:
        query = query.where(Farmer.submitted_at >= _day(submitted_from))
    if submitted_to:
        query = query.where(Farmer.submitted_at < _day(submitted_to, end=True))
    if q and q.strip():
        term = q.strip().lower()
        digits = "".join(ch for ch in term if ch.isdigit()).lstrip("0")  # 0733... (local) matches +254733...
        conds = [func.lower(Farmer.full_name).like(f"%{term}%"), func.lower(Farmer.profile_name).like(f"%{term}%")]
        if len(digits) >= 3:
            conds.append(Farmer.wa_id.like(f"%{digits}%"))
        query = query.where(or_(*conds))
    total = (await session.execute(select(func.count()).select_from(query.subquery()))).scalar_one()
    col = {"submitted_at": Farmer.submitted_at, "created_at": Farmer.created_at, "full_name": Farmer.full_name}[sort]
    ordered = col.desc().nulls_last() if order == "desc" else col.asc().nulls_last()
    rows = (await session.execute(query.order_by(ordered, Farmer.id).limit(limit).offset(offset))).scalars().all()
    return {"total": total, "items": [farmer_row(f) for f in rows], "limit": limit, "offset": offset}


async def _farmer(session: AsyncSession, farmer_id: uuid.UUID) -> Farmer:
    f = await session.get(Farmer, farmer_id)
    if f is None:
        raise HTTPException(404, "farmer not found")
    return f


@router.get("/farmers/{farmer_id}")
async def get_farmer(farmer_id: uuid.UUID, session: AsyncSession = Depends(get_session),
                     c: Container = Depends(get_container)):
    f = await _farmer(session, farmer_id)
    s = c.settings
    org = (await session.execute(
        select(FarmerOrganization).where(FarmerOrganization.farmer_id == f.id))).scalar_one_or_none()
    files = (await session.execute(
        select(Media).where(Media.owner_type == MediaOwner.FARMER.value, Media.owner_id == f.id).order_by(Media.created_at)
    )).scalars().all()
    ident = (await session.execute(
        select(IdentityDocument).where(IdentityDocument.farmer_id == f.id).order_by(IdentityDocument.created_at)
    )).scalars().all()
    crops = (await session.execute(
        select(CropRegistration).where(CropRegistration.farmer_id == f.id).order_by(CropRegistration.created_at)
    )).scalars().all()
    sess = (await session.execute(
        select(ConversationSession).where(ConversationSession.phone == f.wa_id))).scalar_one_or_none()
    recent = (await session.execute(
        select(Message).where(Message.farmer_id == f.id).order_by(Message.created_at.desc()).limit(30)
    )).scalars().all()
    cat = await Catalog.load(session)
    history = await reviews(session, ReviewEntity.FARMER, f.id)
    return {
        **farmer_row(f), "profile_name": f.profile_name, "farmer_type_other": f.farmer_type_other,
        "consent_given": f.consent_given, "consent_text_version": f.consent_text_version,
        "consent_at": iso(f.consent_at),
        "review_note": f.review_note, "review_requested_fields": f.review_requested_fields,
        "reviewed_by": f.reviewed_by, "reviewed_at": iso(f.reviewed_at),
        # verification summary (advisory; id_extracted_name is sensitive and appears only here)
        "verification": {
            "name_match_status": f.name_match_status, "name_match_score": num(f.name_match_score),
            "id_extracted_name": f.id_extracted_name, "face_match_status": f.face_match_status,
            "face_match_score": num(f.face_match_score), "provider_ref": f.verification_provider_ref,
            "checked_at": iso(f.verification_checked_at),
        },
        "organization": None if org is None else {
            "org_name": org.org_name, "legal_structure": org.legal_structure,
            "registration_number": org.registration_number, "member_count": org.member_count,
            "applicant_role": org.applicant_role,
        },
        "files": [media_row(m, s) for m in files],  # the registration certificate (checked by hand)
        "identity_documents": [
            {"id": str(d.id), "kind": d.kind, "id_document_type": d.id_document_type, "status": d.status,
             "mime": d.mime_type, "size": d.size_bytes, "attempt": d.attempt, "challenge": d.challenge,
             "quality_result": d.quality_result,
             "name_check_status": d.name_check_status, "name_match_score": num(d.name_match_score),
             "extracted_name": d.extracted_name, "name_check_attempts": d.name_check_attempts,
             "name_extract_method": d.name_extract_method, "name_extract_confidence": num(d.name_extract_confidence),
             "name_checked_at": iso(d.name_checked_at),
             "name_match_detail": d.name_match_detail,  # which layer decided, tokens found, scores (no OCR text)
             "face_check_status": d.face_check_status, "face_check_attempts": d.face_check_attempts,
             "face_compared_id_document_id": str(d.face_compared_id_document_id) if d.face_compared_id_document_id else None,
             "face_verified": d.face_verified, "face_similarity": num(d.face_similarity),
             "face_threshold": num(d.face_threshold), "face_confidence_band": d.face_confidence_band,
             "face_selfie_quality_ok": d.face_selfie_quality_ok, "face_found_id": d.face_found_id,
             "face_found_selfie": d.face_found_selfie, "face_model": d.face_model,
             "face_processing_ms": num(d.face_processing_ms), "face_warnings": d.face_warnings,
             "face_error_message": d.face_error_message, "face_checked_at": iso(d.face_checked_at),
             "uploaded_at": iso(d.uploaded_at),
             "file": file_link(s, "identity", d.id, d.mime_type)}
            for d in ident
        ],
        "crops": [crop_row(cr, cat) for cr in crops],
        "review_history": history,
        "session": None if sess is None else {
            "current_flow": sess.current_flow, "current_step": sess.current_step, "handoff": sess.handoff,
            "handoff_reason": sess.handoff_reason, "last_inbound_at": iso(sess.last_inbound_at),
        },
        "recent_messages": [
            {"direction": m.direction, "type": m.type, "text": (m.content or {}).get("text"), "status": m.status,
             "at": iso(m.created_at)} for m in reversed(recent)
        ],
        # added
        "can_review": f.status == FarmerStatus.PENDING_REVIEW.value and f.deleted_at is None,
        "review_fields": {k: v for k, v in FARMER_FIELD_LABELS.items()
                          if not (k == "organization" and f.farmer_type in (None, "individual"))},
    }


@router.get("/farmers/{farmer_id}/review-actions")
async def farmer_review_actions(farmer_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    """Audit: every review decision on this farmer, oldest first, with its WhatsApp notification state."""
    f = await _farmer(session, farmer_id)
    return {"items": await reviews(session, ReviewEntity.FARMER, f.id)}


@router.post("/farmers/{farmer_id}/review")
async def review_farmer(farmer_id: uuid.UUID, body: ReviewDecision, actor: User = Depends(ops_staff),
                        session: AsyncSession = Depends(get_session)):
    f = await _farmer(session, farmer_id)
    if f.deleted_at is not None:
        raise HTTPException(404, "farmer not found")
    try:
        d = await R.review_farmer(session, f, ReviewAction(body.action), body.note, body.fields, actor,
                                  body.expected_updated_at)
    except R.ReviewError as e:
        raise review_error(e) from None
    return {"farmer_id": str(f.id), "status": d.status, "notification": "queued",
            "review_action_id": str(d.review_action.id), "notification_id": str(d.notification.id),
            "updated_at": iso(f.updated_at)}


@router.post("/farmers/{farmer_id}/handoff/release")
async def release_handoff(farmer_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    """Give the conversation back to the WhatsApp flow after a human handoff."""
    sess = (await session.execute(
        select(ConversationSession).where(ConversationSession.farmer_id == farmer_id))).scalar_one_or_none()
    if sess is None or not sess.handoff:
        raise HTTPException(409, "farmer is not in human handoff")
    sess.handoff, sess.handoff_reason, sess.resume_step = False, None, None
    return {"farmer_id": str(farmer_id), "handoff": False}

