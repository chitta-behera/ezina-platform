"""Farmer persistence: create on consent, load for an update, submit, cancel, anonymise."""
from __future__ import annotations

import uuid

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import utcnow
from app.enums import FarmerStatus, IdentityKind, IdentityStatus, MediaOwner, MediaPurpose
from app.models import CropRegistration, Farmer, FarmerOrganization, IdentityDocument, Media, Message
from app.schemas.conversation import Draft
from app.workflows import farmer_flow, identity_flow
from app.workflows.phone_country import country_from_phone


async def get_farmer(session: AsyncSession, wa_id: str) -> Farmer | None:
    return (await session.execute(select(Farmer).where(Farmer.wa_id == wa_id))).scalar_one_or_none()


async def create_on_consent(session: AsyncSession, wa_id: str, profile_name: str | None, consent_version: str) -> Farmer:
    """The farmer record exists only once consent is given (status in_progress, English; the country comes from the
    phone number's calling code, never asked)."""
    farmer = await get_farmer(session, wa_id)
    if farmer is None:
        farmer = Farmer(wa_id=wa_id, profile_name=profile_name, status=FarmerStatus.IN_PROGRESS.value,
                        language="en", country=country_from_phone(wa_id))
        session.add(farmer)
    farmer.consent_given, farmer.consent_text_version, farmer.consent_at = True, consent_version, utcnow()
    await session.flush()
    return farmer


async def organization(session: AsyncSession, farmer_id: uuid.UUID) -> FarmerOrganization | None:
    return (
        await session.execute(select(FarmerOrganization).where(FarmerOrganization.farmer_id == farmer_id))
    ).scalar_one_or_none()


async def certificate(session: AsyncSession, farmer_id: uuid.UUID) -> Media | None:
    return (
        await session.execute(
            select(Media).where(
                Media.owner_type == MediaOwner.FARMER.value, Media.owner_id == farmer_id,
                Media.purpose == MediaPurpose.ORG_CERTIFICATE.value, Media.deleted_at.is_(None),
            ).order_by(Media.created_at.desc())
        )
    ).scalars().first()


async def draft_from_farmer(session: AsyncSession, farmer: Farmer, identity) -> Draft:
    """The submitted answers as a draft, for a needs_info update or a re-application."""
    d = Draft(
        full_name=farmer.full_name, farmer_type=farmer.farmer_type, farmer_type_other=farmer.farmer_type_other,
        address_text=farmer.address_text, address_lat=farmer.address_lat, address_lng=farmer.address_lng,
        face_check_attempts=await identity.face_attempts(session, farmer.id),
    )
    org = await organization(session, farmer.id)
    if org is not None:
        d.org_name, d.legal_structure, d.member_count = org.org_name, org.legal_structure, org.member_count
        d.registration_number, d.applicant_role = org.registration_number, org.applicant_role
        d.registration_number_skipped = not org.registration_number
    cert = await certificate(session, farmer.id)
    d.org_certificate_media = str(cert.id) if cert else None
    d.org_certificate_skipped = cert is None
    docs = await identity.accepted(session, farmer.id)
    identity_flow.ensure_single_type(d)
    front, selfie = docs.get(IdentityKind.ID_FRONT.value), docs.get(IdentityKind.SELFIE.value)
    if farmer.id_document_status == IdentityStatus.RECEIVED and front is not None:
        d.id_type, d.id_front_doc = front.id_document_type or d.id_type, str(front.id)
    else:
        d.id_deferred = farmer.id_document_status in (IdentityStatus.DEFERRED, IdentityStatus.NOT_PROVIDED)
        d.id_needs_help = farmer.id_document_status == IdentityStatus.NEEDS_HELP
    if farmer.selfie_status == IdentityStatus.RECEIVED and selfie is not None:
        d.selfie_doc = str(selfie.id)
    else:
        d.selfie_deferred = farmer.selfie_status in (IdentityStatus.DEFERRED, IdentityStatus.NOT_PROVIDED)
        d.selfie_needs_help = farmer.selfie_status == IdentityStatus.NEEDS_HELP
    return d


async def submit(session: AsyncSession, farmer: Farmer, d: Draft, identity, media) -> None:
    """Write the answers to the farmer record and send it to the Ops review (pending_review)."""
    farmer.full_name, farmer.farmer_type = d.full_name, d.farmer_type
    farmer.farmer_type_other = d.farmer_type_other if d.farmer_type == "other" else None
    farmer.language, farmer.country = "en", country_from_phone(farmer.wa_id)
    farmer.address_text, farmer.address_lat, farmer.address_lng = d.address_text, d.address_lat, d.address_lng

    org = await organization(session, farmer.id)
    if farmer_flow.is_org(d):
        if org is None:
            org = FarmerOrganization(farmer_id=farmer.id, org_name=d.org_name or "")
            session.add(org)
        org.org_name, org.legal_structure = d.org_name or "", d.legal_structure
        org.registration_number = d.registration_number
        org.member_count, org.applicant_role = d.member_count, d.applicant_role
    elif org is not None:
        await session.delete(org)

    # only the certificate in the answers is kept (an individual farmer keeps none)
    keep = d.org_certificate_media if farmer_flow.is_org(d) else None
    old = (
        await session.execute(
            select(Media.id).where(
                Media.owner_type == MediaOwner.FARMER.value, Media.owner_id == farmer.id,
                Media.purpose == MediaPurpose.ORG_CERTIFICATE.value, Media.deleted_at.is_(None),
            )
        )
    ).scalars().all()
    await media.soft_delete(session, [m for m in old if str(m) != keep])

    farmer.id_document_status = identity_flow.id_status(d).value
    farmer.selfie_status = identity_flow.selfie_status(d).value
    await refresh_verification_summary(session, farmer, identity)

    farmer.status = FarmerStatus.PENDING_REVIEW.value
    farmer.submitted_at = utcnow()
    farmer.review_note, farmer.review_requested_fields = None, None
    await session.flush()


async def refresh_verification_summary(session: AsyncSession, farmer: Farmer, identity) -> None:
    """Copy the latest name / face check results onto the farmer for the Ops review (advisory only)."""
    docs = await identity.accepted(session, farmer.id)
    front, selfie = docs.get(IdentityKind.ID_FRONT.value), docs.get(IdentityKind.SELFIE.value)
    farmer.name_match_status = front.name_check_status if front else None
    farmer.name_match_score = front.name_match_score if front else None
    farmer.id_extracted_name = front.extracted_name if front else None
    farmer.face_match_status = selfie.face_check_status if selfie else None
    farmer.face_match_score = selfie.face_similarity if selfie else None
    refs = [f"{d.kind.lower()}:{d.id}" for d in (front, selfie) if d is not None]
    farmer.verification_provider_ref = ("ezina_id_verify " + " ".join(refs)) if refs else None
    times = [t for t in (front.name_checked_at if front else None, selfie.face_checked_at if selfie else None) if t]
    farmer.verification_checked_at = max(times) if times else None


async def delete_in_progress(session: AsyncSession, farmer: Farmer, identity, media) -> None:
    """Cancel before submitting: remove the farmer, their uploads and identity images. Nothing personal remains."""
    if farmer.status != FarmerStatus.IN_PROGRESS:
        raise ValueError("only an in-progress registration can be cancelled this way")
    await identity.delete_all(session, farmer.id)
    ids = (
        await session.execute(
            select(Media.id).where(Media.owner_type == MediaOwner.FARMER.value, Media.owner_id == farmer.id)
        )
    ).scalars().all()
    await media.hard_delete(session, list(ids))
    await session.execute(update(Message).where(Message.farmer_id == farmer.id).values(farmer_id=None))
    await session.delete(farmer)
    await session.flush()


async def anonymize_farmer(session: AsyncSession, farmer: Farmer, storage, identity=None) -> None:
    """Data-deletion request: strip personal data, delete files, keep an inert audit shell.

    `identity` (the IdentityService) hard-deletes ID photos and selfies from the private identity storage; it is
    required whenever the farmer has any, so images can never be left behind.
    """
    if identity is not None:
        await identity.delete_all(session, farmer.id)
    elif (await session.execute(select(IdentityDocument.id).where(IdentityDocument.farmer_id == farmer.id))).first():
        raise RuntimeError("anonymize_farmer needs the identity service to delete this farmer's identity images")
    farmer.id_document_status = farmer.selfie_status = IdentityStatus.NOT_PROVIDED.value
    crop_ids = (
        await session.execute(select(CropRegistration.id).where(CropRegistration.farmer_id == farmer.id))
    ).scalars().all()
    files = (
        await session.execute(
            select(Media).where(
                ((Media.owner_type == MediaOwner.FARMER.value) & (Media.owner_id == farmer.id))
                | ((Media.owner_type == MediaOwner.CROP.value) & (Media.owner_id.in_(crop_ids)))
            )
        )
    ).scalars().all()
    for m in files:
        await storage.delete(m.storage_key)
        await session.delete(m)
    now = utcnow()
    await session.execute(
        update(CropRegistration).where(CropRegistration.farmer_id == farmer.id)
        .values(latitude=None, longitude=None, deleted_at=now)
    )
    org = await organization(session, farmer.id)
    if org is not None:
        await session.delete(org)
    # the audit log keeps the shape of the conversation but not its personal content
    await session.execute(
        update(Message).where(Message.farmer_id == farmer.id)
        .values(wa_id=f"deleted:{farmer.id}", content={}, payload=None)
    )
    farmer.wa_id = f"deleted:{farmer.id}"
    farmer.profile_name = farmer.full_name = farmer.farmer_type_other = None
    farmer.address_text = farmer.address_lat = farmer.address_lng = None
    farmer.id_extracted_name = None
    farmer.opted_out = True
    farmer.deleted_at = farmer.anonymized_at = now
