"""The signed-in buyer: who am I, buyer profile (screen 1), business details (screen 2), documents, submit."""
from __future__ import annotations

import hashlib
import re
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import me_payload
from app.container import Container
from app.database import utcnow
from app.deps import current_user, get_container, get_session, require_roles, same_origin
from app.file_types import ALLOWED, EXTENSION, preview_kind, sniff_mime
from ezina_domain import countries
from ezina_domain.phone_country import country_from_phone
from app.models import Buyer, BuyerDocument, BuyerReviewAction, BuyerStatus, BuyerType, DocKind, Role, User

router = APIRouter(prefix="/api", tags=["buyer"], dependencies=[Depends(same_origin)])
buyer_only = require_roles(Role.BUYER)
EDITABLE = {BuyerStatus.PROFILE.value, BuyerStatus.BUSINESS.value, BuyerStatus.NEEDS_INFORMATION.value}
BUYER_TYPE_LABELS = {
    "individual_trader": "Individual trader", "processor": "Processor", "wholesaler": "Wholesaler",
    "retailer": "Retailer", "exporter": "Exporter", "institution": "Institution", "other": "Other",
}


def _err(field: str, message: str) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, {"field": field, "message": message})


def normalize_phone(raw: str) -> str:
    """E.164: +<country code><number>, 8-15 digits. Spaces, dashes, dots and brackets are ignored."""
    digits = re.sub(r"[\s\-().]", "", raw or "")
    if digits.startswith("00"):
        digits = "+" + digits[2:]
    if not re.fullmatch(r"\+[1-9]\d{7,14}", digits):
        raise _err("phone", f"Enter the number with its country code, for example {countries.default().phone_example}.")
    if (problem := countries.check_phone(digits)) is not None:  # e.g. Zambia: +260 and 9 digits
        raise _err("phone", problem)
    return digits


def _clean(v: str | None) -> str | None:
    v = " ".join((v or "").split())
    return v or None


def document_row(d: BuyerDocument) -> dict:
    return {"id": str(d.id), "kind": d.kind, "mime": d.mime_type, "size": d.size, "name": d.original_name,
            "preview": preview_kind(d.mime_type), "url": f"/api/files/buyer-documents/{d.id}",
            "uploaded_at": d.created_at.isoformat() if d.created_at else None}


async def documents(session: AsyncSession, buyer_id: uuid.UUID) -> list[BuyerDocument]:
    return list((await session.execute(
        select(BuyerDocument).where(BuyerDocument.buyer_id == buyer_id, BuyerDocument.deleted_at.is_(None))
        .order_by(BuyerDocument.created_at)
    )).scalars().all())


def buyer_payload(b: Buyer, docs: list[BuyerDocument]) -> dict:
    return {
        "status": b.status, "editable": b.status in EDITABLE, "status_note": b.status_note,
        "submitted_at": b.submitted_at.isoformat() if b.submitted_at else None,
        "profile": {"phone": b.phone, "phone_verified": b.phone_verified_at is not None, "buyer_type": b.buyer_type,
                    "buyer_type_other": b.buyer_type_other, "company_name": b.company_name,
                    "country": b.country},  # from the phone number: tax ID label and check (Zambia: TPIN)
        "business": {"registration_number": b.registration_number, "legal_name": b.legal_name, "tax_id": b.tax_id,
                     "business_address": b.business_address, "website": b.website,
                     "years_in_operation": b.years_in_operation, "contact_person": b.contact_person,
                     "contact_designation": b.contact_designation},
        "documents": [document_row(d) for d in docs],
    }


async def _buyer(session: AsyncSession, user: User) -> Buyer:
    b = await session.get(Buyer, user.id)
    if b is None:  # e.g. created before the buyer row existed
        b = Buyer(user_id=user.id, status=BuyerStatus.PROFILE.value)
        session.add(b)
        await session.flush()
    return b


def _editable(b: Buyer) -> None:
    if b.status not in EDITABLE:
        raise HTTPException(status.HTTP_409_CONFLICT, "Your details are with the Ezina team and can't be changed now.")


# ------------------------------------------------------------------ me
@router.get("/me")
async def me(user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    out = me_payload(user)
    if user.role == Role.BUYER.value:
        b = await _buyer(session, user)
        # where the console sends the buyer next: the two onboarding screens first
        out["buyer_status"] = b.status
        out["next"] = {"profile": "/onboarding/profile", "business": "/onboarding/business"}.get(b.status, "/buyer")
    else:
        out["next"] = "/ops/farmers"  # staff land on the farmer review queue
    return out


# ------------------------------------------------------------------ screen 1: buyer profile
class Profile(BaseModel):
    phone: str = Field(max_length=40)
    buyer_type: BuyerType
    buyer_type_other: str | None = Field(None, max_length=200)
    company_name: str | None = Field(None, max_length=200)


@router.get("/buyer")
async def get_buyer(user: User = Depends(buyer_only), session: AsyncSession = Depends(get_session)):
    b = await _buyer(session, user)
    return buyer_payload(b, await documents(session, b.user_id))


@router.put("/buyer/profile")
async def put_profile(body: Profile, user: User = Depends(buyer_only), session: AsyncSession = Depends(get_session)):
    b = await _buyer(session, user)
    _editable(b)
    other, company = _clean(body.buyer_type_other), _clean(body.company_name)
    if body.buyer_type == BuyerType.OTHER and not other:
        raise _err("buyer_type_other", "Please describe your type of business.")
    if body.buyer_type != BuyerType.INDIVIDUAL_TRADER and not company:
        raise _err("company_name", "Please enter your company or business name.")
    b.phone = normalize_phone(body.phone)
    b.country = country_from_phone(b.phone)  # currency and time zone of buying requests
    b.buyer_type = body.buyer_type.value
    b.buyer_type_other = other if body.buyer_type == BuyerType.OTHER else None
    b.company_name = company
    if b.status == BuyerStatus.PROFILE.value:
        b.status = BuyerStatus.BUSINESS.value
    return buyer_payload(b, await documents(session, b.user_id))


# ------------------------------------------------------------------ screen 2: business details
class Business(BaseModel):
    registration_number: str | None = Field(None, max_length=100)
    legal_name: str | None = Field(None, max_length=200)
    tax_id: str | None = Field(None, max_length=100)
    business_address: str | None = Field(None, max_length=1000)
    website: str | None = Field(None, max_length=300)
    years_in_operation: int | None = Field(None, ge=0, le=200)
    contact_person: str | None = Field(None, max_length=200)
    contact_designation: str | None = Field(None, max_length=200)
    submit: bool = False  # false: save as draft; true: save and send for verification

    @field_validator("website")
    @classmethod
    def _website(cls, v: str | None) -> str | None:
        v = (v or "").strip()
        if not v:
            return None
        if not re.match(r"^https?://", v, re.I):
            v = "https://" + v
        if not re.fullmatch(r"https?://[A-Za-z0-9.-]+\.[A-Za-z]{2,}(:\d+)?(/\S*)?", v):
            raise ValueError("Please enter a website address like www.example.com.")
        return v


REQUIRED_BUSINESS = {
    "registration_number": "Please enter the company registration number.",
    "legal_name": "Please enter the registered legal name.",
    "tax_id": "Please enter the tax ID.",
    "business_address": "Please enter the business address.",
    "years_in_operation": "Please enter the years in operation.",
    "contact_person": "Please enter the contact person.",
    "contact_designation": "Please enter the contact person's designation.",
}


def missing_for_submit(b: Buyer, docs: list[BuyerDocument]) -> tuple[str, str] | None:
    """The first missing item before a buyer can be sent for verification, or None."""
    if not b.phone or not b.buyer_type:
        return ("profile", "Please complete your buyer profile first.")
    kinds = {d.kind for d in docs}
    if b.buyer_type == BuyerType.INDIVIDUAL_TRADER.value:  # individual traders: identity evidence only
        if DocKind.IDENTITY_EVIDENCE.value not in kinds:
            return ("identity_evidence", "Please upload your identity document.")
        return None
    for f, msg in REQUIRED_BUSINESS.items():
        if getattr(b, f) in (None, ""):
            return (f, msg)
    if DocKind.REGISTRATION_CERTIFICATE.value not in kinds:
        return ("registration_certificate", "Please upload the registration certificate.")
    return None


@router.put("/buyer/business")
async def put_business(body: Business, user: User = Depends(buyer_only), session: AsyncSession = Depends(get_session)):
    b = await _buyer(session, user)
    _editable(b)
    if b.status == BuyerStatus.PROFILE.value:
        raise HTTPException(status.HTTP_409_CONFLICT, "Please complete your buyer profile first.")
    if b.buyer_type != BuyerType.INDIVIDUAL_TRADER.value:
        for f in ("registration_number", "legal_name", "tax_id", "business_address", "contact_person",
                  "contact_designation"):
            setattr(b, f, _clean(getattr(body, f)) if f != "business_address" else (body.business_address or "").strip() or None)
        b.website, b.years_in_operation = body.website, body.years_in_operation
        if b.tax_id and (problem := countries.check_tax_id(b.country, b.tax_id)) is not None:  # Zambia: TPIN
            raise _err("tax_id", problem)
    docs = await documents(session, b.user_id)
    if body.submit:
        missing = missing_for_submit(b, docs)
        if missing:
            await session.commit()  # the draft is kept even though it can't be sent yet
            raise _err(*missing)
        before = b.status
        b.status, b.submitted_at, b.status_note = BuyerStatus.SUBMITTED.value, utcnow(), None
        session.add(BuyerReviewAction(buyer_id=b.user_id, from_status=before, to_status=b.status, actor_id=user.id,
                                      note="submitted by the buyer"))
    return buyer_payload(b, docs)


# ------------------------------------------------------------------ documents
@router.post("/buyer/documents", status_code=201)
async def upload_document(
    kind: Literal["registration_certificate", "identity_evidence"] = Form(...),
    file: UploadFile = File(...),
    user: User = Depends(buyer_only),
    session: AsyncSession = Depends(get_session),
    c: Container = Depends(get_container),
):
    b = await _buyer(session, user)
    _editable(b)
    limit = c.settings.core_max_upload_mb * 1024 * 1024
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise _err(kind, f"The file is too large (at most {c.settings.core_max_upload_mb} MB).")
    mime = sniff_mime(data)  # the real type, from the bytes
    if mime not in ALLOWED:
        raise _err(kind, "Please upload a photo (JPEG, PNG or WebP) or a PDF.")
    key = f"buyers/{b.user_id}/{kind}/{uuid.uuid4()}.{EXTENSION[mime]}"
    await c.storage.put(key, data)
    now = utcnow()
    for old in await documents(session, b.user_id):  # one current document per kind; the old one is kept, hidden
        if old.kind == kind:
            old.deleted_at = now
    name = re.sub(r"[^\w.\- ]", "_", (file.filename or "").strip())[:200] or None
    row = BuyerDocument(buyer_id=b.user_id, kind=kind, storage_key=key, mime_type=mime, size=len(data),
                        sha256=hashlib.sha256(data).hexdigest(), original_name=name, created_at=now)
    session.add(row)
    await session.flush()
    return document_row(row)
