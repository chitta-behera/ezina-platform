"""Operations (Ops review) endpoints, protected by ADMIN_API_KEY. Only humans on the Ezina team approve anything."""
from __future__ import annotations

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_container, get_session, require_admin
from app.api.files import file_link
from app.enums import CropStatus, FarmerStatus, MediaOwner, ReviewAction, ReviewEntity
from app.models import (
    ConversationSession,
    CropRegistration,
    CropRegistrationHistory,
    Farmer,
    IdentityDocument,
    Media,
    Message,
    ReviewActionLog,
)
from app.services import crop_service, farmer_service, review_service
from app.services.container import Container
from app.services.conversation_service import release_handoff
from app.workflows import crop_catalog, crop_flow, farmer_flow

router = APIRouter(prefix="/api/admin", dependencies=[Depends(require_admin)], tags=["admin"])


def _iso(v) -> str | None:
    return v.isoformat() if v is not None else None


def _num(v) -> float | None:
    return float(v) if v is not None else None


def _farmer_row(f: Farmer) -> dict:
    return {
        "id": str(f.id), "wa_id": f.wa_id, "full_name": f.full_name, "farmer_type": f.farmer_type,
        "status": f.status, "country": f.country, "language": f.language,
        "address_text": f.address_text, "address_lat": f.address_lat, "address_lng": f.address_lng,
        "id_document_status": f.id_document_status, "selfie_status": f.selfie_status,
        "name_match_status": f.name_match_status, "face_match_status": f.face_match_status,
        "opted_out": f.opted_out, "submitted_at": _iso(f.submitted_at), "created_at": _iso(f.created_at),
    }


def _media_row(m: Media, settings) -> dict:
    return {"id": str(m.id), "purpose": m.purpose, "mime": m.mime_type, "size": m.size, "storage_key": m.storage_key,
            "sha256": m.sha256, "created_at": _iso(m.created_at), "deleted_at": _iso(m.deleted_at),
            "file": file_link(settings, "media", m.id, m.mime_type)}


def _crop_row(c: CropRegistration) -> dict:
    return {
        "id": str(c.id), "farmer_id": str(c.farmer_id), "crop_id": c.crop_id,
        "crop_name": crop_catalog.display_name(c.crop_id), "status": c.status, "version": c.version,
        "latitude": c.latitude, "longitude": c.longitude, "location_accuracy": c.location_accuracy,
        "area_value": c.area_value, "area_unit": c.area_unit, "area_hectares": c.area_hectares,
        "variety_type": c.variety_type, "variety_id": c.variety_id, "variety_other_text": c.variety_other_text,
        "variety_unknown": c.variety_unknown,
        "planting_month": _iso(c.planting_month), "expected_harvest_month": _iso(c.expected_harvest_month),
        "expected_qty_value": c.expected_qty_value, "expected_qty_unit": c.expected_qty_unit,
        "kg_per_bag": c.kg_per_bag, "expected_qty_kg": c.expected_qty_kg,
        "sale_qty_value": c.sale_qty_value, "sale_qty_kg": c.sale_qty_kg,
        "review_note": c.review_note, "review_requested_fields": c.review_requested_fields,
        "reviewed_by": c.reviewed_by, "reviewed_at": _iso(c.reviewed_at), "submitted_at": _iso(c.submitted_at),
        "deleted_at": _iso(c.deleted_at), "created_at": _iso(c.created_at),
    }


async def _reviews(session: AsyncSession, entity: ReviewEntity, entity_id: uuid.UUID) -> list[dict]:
    rows = (await session.execute(
        select(ReviewActionLog).where(ReviewActionLog.entity_type == entity.value, ReviewActionLog.entity_id == entity_id)
        .order_by(ReviewActionLog.created_at)
    )).scalars().all()
    return [{"action": r.action, "note": r.note, "requested_fields": r.requested_fields, "ops_user_id": r.ops_user_id,
             "at": _iso(r.created_at)} for r in rows]


# ------------------------------------------------------------------ farmers
@router.get("/farmers")
async def list_farmers(
    status: FarmerStatus | None = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_session),
):
    q = select(Farmer).where(Farmer.deleted_at.is_(None))
    if status:
        q = q.where(Farmer.status == status.value)
    total = (await session.execute(select(func.count()).select_from(q.subquery()))).scalar_one()
    rows = (await session.execute(q.order_by(Farmer.created_at.desc()).limit(limit).offset(offset))).scalars().all()
    return {"total": total, "items": [_farmer_row(f) for f in rows]}


@router.get("/farmers/{farmer_id}")
async def get_farmer(
    farmer_id: uuid.UUID, session: AsyncSession = Depends(get_session), c: Container = Depends(get_container)
):
    f = await session.get(Farmer, farmer_id)
    if f is None:
        raise HTTPException(404, "farmer not found")
    org = await farmer_service.organization(session, f.id)
    files = (await session.execute(
        select(Media).where(Media.owner_type == MediaOwner.FARMER.value, Media.owner_id == f.id).order_by(Media.created_at)
    )).scalars().all()
    # identity images: no storage key; a signed, short-lived link (viewing is logged by the file endpoint)
    ident = (await session.execute(
        select(IdentityDocument).where(IdentityDocument.farmer_id == f.id).order_by(IdentityDocument.created_at)
    )).scalars().all()
    crops = (await session.execute(
        select(CropRegistration).where(CropRegistration.farmer_id == f.id).order_by(CropRegistration.created_at)
    )).scalars().all()
    sess = (await session.execute(
        select(ConversationSession).where(ConversationSession.phone == f.wa_id)
    )).scalar_one_or_none()
    recent = (await session.execute(
        select(Message).where(Message.farmer_id == f.id).order_by(Message.created_at.desc()).limit(30)
    )).scalars().all()
    return {
        **_farmer_row(f), "profile_name": f.profile_name, "farmer_type_other": f.farmer_type_other,
        "consent_given": f.consent_given, "consent_text_version": f.consent_text_version,
        "consent_at": _iso(f.consent_at),
        "review_note": f.review_note, "review_requested_fields": f.review_requested_fields,
        "reviewed_by": f.reviewed_by, "reviewed_at": _iso(f.reviewed_at),
        # verification summary (advisory; id_extracted_name is sensitive and appears only here)
        "verification": {
            "name_match_status": f.name_match_status, "name_match_score": _num(f.name_match_score),
            "id_extracted_name": f.id_extracted_name, "face_match_status": f.face_match_status,
            "face_match_score": _num(f.face_match_score), "provider_ref": f.verification_provider_ref,
            "checked_at": _iso(f.verification_checked_at),
        },
        "organization": None if org is None else {
            "org_name": org.org_name, "legal_structure": org.legal_structure,
            "registration_number": org.registration_number, "member_count": org.member_count,
            "applicant_role": org.applicant_role,
        },
        "files": [_media_row(m, c.settings) for m in files],  # the registration certificate (checked by hand)
        "identity_documents": [
            {"id": str(d.id), "kind": d.kind, "id_document_type": d.id_document_type, "status": d.status,
             "mime": d.mime_type, "size": d.size_bytes, "attempt": d.attempt, "challenge": d.challenge,
             "quality_result": d.quality_result,
             "name_check_status": d.name_check_status, "name_match_score": _num(d.name_match_score),
             "extracted_name": d.extracted_name, "name_check_attempts": d.name_check_attempts,
             "name_extract_method": d.name_extract_method, "name_extract_confidence": _num(d.name_extract_confidence),
             "name_checked_at": _iso(d.name_checked_at),
             "face_check_status": d.face_check_status, "face_check_attempts": d.face_check_attempts,
             "face_compared_id_document_id": str(d.face_compared_id_document_id) if d.face_compared_id_document_id else None,
             "face_verified": d.face_verified, "face_similarity": _num(d.face_similarity),
             "face_threshold": _num(d.face_threshold), "face_confidence_band": d.face_confidence_band,
             "face_selfie_quality_ok": d.face_selfie_quality_ok, "face_found_id": d.face_found_id,
             "face_found_selfie": d.face_found_selfie, "face_model": d.face_model,
             "face_processing_ms": _num(d.face_processing_ms), "face_warnings": d.face_warnings,
             "face_error_message": d.face_error_message, "face_checked_at": _iso(d.face_checked_at),
             "uploaded_at": _iso(d.uploaded_at),
             "file": file_link(c.settings, "identity", d.id, d.mime_type)}
            for d in ident
        ],
        "crops": [_crop_row(c) for c in crops],
        "review_history": await _reviews(session, ReviewEntity.FARMER, f.id),
        "session": None if sess is None else {
            "current_flow": sess.current_flow, "current_step": sess.current_step, "handoff": sess.handoff,
            "handoff_reason": sess.handoff_reason, "last_inbound_at": _iso(sess.last_inbound_at),
        },
        "recent_messages": [
            {"direction": m.direction, "type": m.type, "text": (m.content or {}).get("text"), "status": m.status,
             "at": _iso(m.created_at)} for m in reversed(recent)
        ],
    }


class ReviewDecision(BaseModel):
    action: Literal["approve", "reject", "request_info"]
    note: str | None = Field(None, max_length=1000, description="Sent to the farmer. Required to reject.")
    fields: list[str] | None = Field(None, description="request_info: the field groups the farmer must update")
    ops_user: str | None = Field(None, max_length=200)


@router.get("/review-fields")
async def review_fields():
    """The field groups Ops can ask a farmer to update (request_info)."""
    return {"farmer": farmer_flow.GROUP_LABELS, "crop": crop_flow.GROUP_LABELS}


@router.post("/farmers/{farmer_id}/review")
async def review_farmer(
    farmer_id: uuid.UUID, body: ReviewDecision,
    session: AsyncSession = Depends(get_session), c: Container = Depends(get_container),
):
    f = await session.get(Farmer, farmer_id)
    if f is None or f.deleted_at is not None:
        raise HTTPException(404, "farmer not found")
    try:
        notified = await review_service.review_farmer(
            session, c, f, ReviewAction(body.action), body.note, body.fields, body.ops_user
        )
    except review_service.ReviewError as e:
        raise HTTPException(e.status_code, str(e)) from None
    return {"farmer_id": str(f.id), "status": f.status, "notification": notified}


@router.post("/farmers/{farmer_id}/handoff/release")
async def release(farmer_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    if not await release_handoff(session, farmer_id):
        raise HTTPException(409, "farmer is not in human handoff")
    return {"farmer_id": str(farmer_id), "handoff": False}


# ------------------------------------------------------------------ crops
@router.get("/crops")
async def list_crops(
    status: CropStatus | None = None,
    farmer_id: uuid.UUID | None = None,
    visible_to_buyers: bool = Query(False, description="only crops buyers may see (the shared buyer-visibility rule)"),
    include_deleted: bool = False,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_session),
):
    if visible_to_buyers:
        q = crop_service.buyer_visible_crops()
    else:
        q = select(CropRegistration)
        if not include_deleted:
            q = q.where(CropRegistration.deleted_at.is_(None))
    if status:
        q = q.where(CropRegistration.status == status.value)
    if farmer_id:
        q = q.where(CropRegistration.farmer_id == farmer_id)
    total = (await session.execute(select(func.count()).select_from(q.subquery()))).scalar_one()
    rows = (await session.execute(
        q.order_by(CropRegistration.created_at.desc()).limit(limit).offset(offset)
    )).scalars().all()
    return {"total": total, "items": [_crop_row(c) for c in rows]}


@router.get("/crops/{crop_id}")
async def get_crop(
    crop_id: uuid.UUID, session: AsyncSession = Depends(get_session), c: Container = Depends(get_container)
):
    crop = await session.get(CropRegistration, crop_id)
    if crop is None:
        raise HTTPException(404, "crop not found")
    files = (await session.execute(
        select(Media).where(Media.owner_type == MediaOwner.CROP.value, Media.owner_id == crop.id).order_by(Media.created_at)
    )).scalars().all()
    history = (await session.execute(
        select(CropRegistrationHistory).where(CropRegistrationHistory.crop_registration_id == crop.id)
        .order_by(CropRegistrationHistory.created_at)
    )).scalars().all()
    return {
        **_crop_row(crop),
        "photos": [_media_row(m, c.settings) for m in files],
        "history": [{"version": h.version, "change_type": h.change_type, "changed_by": h.changed_by,
                     "data": h.data_json, "at": _iso(h.created_at)} for h in history],
        "review_history": await _reviews(session, ReviewEntity.CROP, crop.id),
    }


@router.post("/crops/{crop_id}/review")
async def review_crop(
    crop_id: uuid.UUID, body: ReviewDecision,
    session: AsyncSession = Depends(get_session), c: Container = Depends(get_container),
):
    crop = await session.get(CropRegistration, crop_id)
    if crop is None:
        raise HTTPException(404, "crop not found")
    farmer = await session.get(Farmer, crop.farmer_id)
    try:
        notified = await review_service.review_crop(
            session, c, crop, farmer, ReviewAction(body.action), body.note, body.fields, body.ops_user
        )
    except review_service.ReviewError as e:
        raise HTTPException(e.status_code, str(e)) from None
    return {"crop_id": str(crop.id), "status": crop.status, "notification": notified}
