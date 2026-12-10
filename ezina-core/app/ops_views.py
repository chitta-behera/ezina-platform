"""Response shapes of the Ops review API (farmers, crops, files). The fields ezina-connect's admin API returned are
kept unchanged; new fields are only added (ops_user_name, phone_masked, crop_name lookups, notifications, diff, ...)."""
from __future__ import annotations

import hashlib
import hmac
import secrets
import time
import uuid
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.models import User
from ezina_domain.enums import ReviewAction, ReviewEntity
from ezina_domain.file_types import preview_kind
from ezina_domain.models import (
    Crop,
    CropRegistration,
    CropRegistrationHistory,
    CropVariety,
    Farmer,
    Media,
    ReviewActionLog,
    ReviewNotification,
)

FileKind = Literal["media", "identity"]
_PROCESS_KEY = secrets.token_urlsafe(32)  # without CORE_SECRET_KEY links work until the process restarts


def iso(v) -> str | None:
    return v.isoformat() if v is not None else None


def num(v) -> float | None:
    return float(v) if v is not None else None


def mask_phone(value: str | None) -> str:
    """+254712345678 -> +25*******678 (as in ezina-connect's logs)."""
    if not value:
        return ""
    s = str(value)
    return "***" if len(s) <= 6 else s[:3] + "*" * (len(s) - 6) + s[-3:]


# ------------------------------------------------------------------ signed file links
def signing_key(settings: Settings) -> str:
    return settings.core_secret_key.get_secret_value() or _PROCESS_KEY


def signature(key: str, kind: str, file_id: str, exp: int) -> str:
    return hmac.new(key.encode(), f"{kind}:{file_id}:{exp}".encode(), hashlib.sha256).hexdigest()


def file_link(settings: Settings, kind: FileKind, file_id: uuid.UUID, mime: str | None) -> dict:
    """{"url", "preview", "expires_at"}; preview: image | pdf | download. Same shape as before the move."""
    exp = int(time.time()) + settings.admin_file_url_ttl_seconds
    url = f"/api/admin/files/{kind}/{file_id}?exp={exp}&sig={signature(signing_key(settings), kind, str(file_id), exp)}"
    return {"url": url, "preview": preview_kind(mime), "expires_at": exp}


# ------------------------------------------------------------------ rows
FLAGGED = {"MISMATCH", "PARTIAL"}


def farmer_row(f: Farmer) -> dict:
    return {
        "id": str(f.id), "wa_id": f.wa_id, "full_name": f.full_name, "farmer_type": f.farmer_type,
        "status": f.status, "country": f.country, "language": f.language,
        "address_text": f.address_text, "address_lat": f.address_lat, "address_lng": f.address_lng,
        "id_document_status": f.id_document_status, "selfie_status": f.selfie_status,
        "name_match_status": f.name_match_status, "face_match_status": f.face_match_status,
        "opted_out": f.opted_out, "submitted_at": iso(f.submitted_at), "created_at": iso(f.created_at),
        # added
        "phone_masked": mask_phone(f.wa_id), "updated_at": iso(f.updated_at),
        "name_match_score": num(f.name_match_score), "face_match_score": num(f.face_match_score),
        "verification_flagged": (f.name_match_status or "").upper() in FLAGGED
        or (f.face_match_status or "").upper() in FLAGGED,
    }


def media_row(m: Media, settings: Settings) -> dict:
    return {"id": str(m.id), "purpose": m.purpose, "mime": m.mime_type, "size": m.size, "storage_key": m.storage_key,
            "sha256": m.sha256, "created_at": iso(m.created_at), "deleted_at": iso(m.deleted_at),
            "file": file_link(settings, "media", m.id, m.mime_type)}


class Catalog:
    """Crop and variety names from the crops / crop_varieties tables (ezina-connect syncs them from crops.yaml)."""

    def __init__(self, crops: dict[str, str], varieties: dict[str, str]):
        self.crops, self.varieties = crops, varieties

    @classmethod
    async def load(cls, session: AsyncSession) -> "Catalog":
        crops = {c.id: (c.names_by_locale or {}).get("en") or c.id
                 for c in (await session.execute(select(Crop))).scalars()}
        varieties = {v.id: v.name for v in (await session.execute(select(CropVariety))).scalars()}
        return cls(crops, varieties)

    def crop(self, crop_id: str | None) -> str:
        return self.crops.get(crop_id or "", crop_id or "")

    def variety(self, c: CropRegistration) -> str | None:
        if c.variety_unknown:
            return "Not known"
        return self.varieties.get(c.variety_id or "") or c.variety_other_text


def crop_row(c: CropRegistration, cat: Catalog) -> dict:
    return {
        "id": str(c.id), "farmer_id": str(c.farmer_id), "crop_id": c.crop_id,
        "crop_name": cat.crop(c.crop_id), "status": c.status, "version": c.version,
        "latitude": c.latitude, "longitude": c.longitude, "location_accuracy": c.location_accuracy,
        "area_value": c.area_value, "area_unit": c.area_unit, "area_hectares": c.area_hectares,
        "variety_type": c.variety_type, "variety_id": c.variety_id, "variety_other_text": c.variety_other_text,
        "variety_unknown": c.variety_unknown,
        "planting_month": iso(c.planting_month), "expected_harvest_month": iso(c.expected_harvest_month),
        "expected_qty_value": c.expected_qty_value, "expected_qty_unit": c.expected_qty_unit,
        "kg_per_bag": c.kg_per_bag, "expected_qty_kg": c.expected_qty_kg,
        "sale_qty_value": c.sale_qty_value, "sale_qty_kg": c.sale_qty_kg,
        "review_note": c.review_note, "review_requested_fields": c.review_requested_fields,
        "reviewed_by": c.reviewed_by, "reviewed_at": iso(c.reviewed_at), "submitted_at": iso(c.submitted_at),
        "deleted_at": iso(c.deleted_at), "created_at": iso(c.created_at),
        # added
        "variety_name": cat.variety(c), "updated_at": iso(c.updated_at),
    }


def farmer_summary(f: Farmer) -> dict:
    return {"id": str(f.id), "full_name": f.full_name, "status": f.status, "phone_masked": mask_phone(f.wa_id),
            "farmer_type": f.farmer_type, "country": f.country, "address_text": f.address_text}


def approve_block(c: CropRegistration, f: Farmer) -> str | None:
    """Why Approve is not possible now (None: it is)."""
    if c.deleted_at is not None:
        return "The farmer deleted this crop."
    if c.status != "pending_review":
        return f"The crop is {c.status.replace('_', ' ')}; only crops pending review can be approved."
    if f.status != "approved":
        return f"The farmer is {f.status.replace('_', ' ')}. Approve the farmer first."
    return None


# ------------------------------------------------------------------ audit, notifications
async def user_names(session: AsyncSession, ids: set[str]) -> dict[str, str]:
    uuids = []
    for i in ids:
        try:
            uuids.append(uuid.UUID(i))
        except (ValueError, TypeError):
            pass  # older decisions carry a free-text reviewer name
    if not uuids:
        return {}
    rows = (await session.execute(select(User).where(User.id.in_(uuids)))).scalars()
    return {str(u.id): f"{u.first_name} {u.last_name}".strip() for u in rows}


async def reviews(session: AsyncSession, entity: ReviewEntity, entity_id: uuid.UUID) -> list[dict]:
    rows = (await session.execute(
        select(ReviewActionLog).where(ReviewActionLog.entity_type == entity.value, ReviewActionLog.entity_id == entity_id)
        .order_by(ReviewActionLog.created_at)
    )).scalars().all()
    notifs = {n.review_action_id: n for n in (await session.execute(
        select(ReviewNotification).where(ReviewNotification.entity_type == entity.value,
                                         ReviewNotification.entity_id == entity_id)
    )).scalars()}
    names = await user_names(session, {r.ops_user_id for r in rows if r.ops_user_id})
    return [{"action": r.action, "note": r.note, "requested_fields": r.requested_fields, "ops_user_id": r.ops_user_id,
             "at": iso(r.created_at),
             # added
             "id": str(r.id), "ops_user_name": names.get(r.ops_user_id or "", r.ops_user_id),
             "notification": notification_row(notifs.get(r.id))} for r in rows]


def notification_row(n: ReviewNotification | None) -> dict | None:
    if n is None:
        return None
    return {"id": str(n.id), "status": n.status, "result": n.result, "attempts": n.attempts,
            "last_error": n.last_error, "next_attempt_at": iso(n.next_attempt_at), "sent_at": iso(n.sent_at)}


# ------------------------------------------------------------------ crop: changed since the last approval
DIFF_FIELDS = [
    ("crop_id", "Crop"), ("latitude", "Latitude"), ("longitude", "Longitude"), ("area_value", "Area"),
    ("area_unit", "Area unit"), ("variety_id", "Variety"), ("variety_other_text", "Variety (as typed)"),
    ("variety_unknown", "Variety not known"), ("planting_month", "Planting month"),
    ("expected_harvest_month", "Harvest month"), ("expected_qty_value", "Expected quantity"),
    ("expected_qty_unit", "Quantity unit"), ("kg_per_bag", "kg per bag"), ("sale_qty_value", "Quantity for sale"),
    ("photo_ids", "Photos"),
]


def snapshot(crop: CropRegistration, photo_ids: list[str]) -> dict:
    """Same shape as ezina-connect's crop_registration_history.data_json."""
    out = {}
    for col in CropRegistration.__table__.columns:
        v = getattr(crop, col.name)
        out[col.name] = v.isoformat() if hasattr(v, "isoformat") else str(v) if isinstance(v, uuid.UUID) else v
    out["photo_ids"] = photo_ids
    return out


def _show(field: str, v, cat: Catalog):
    if v is None or v == "":
        return None
    if field == "crop_id":
        return cat.crop(v)
    if field == "variety_id":
        return cat.varieties.get(v, v)
    if field in ("planting_month", "expected_harvest_month") and isinstance(v, str):
        return v[:7]  # YYYY-MM
    if field == "photo_ids":
        return f"{len(v)} photo(s)"
    return v


async def changes_since_approval(session: AsyncSession, crop: CropRegistration, photo_ids: list[str],
                                 cat: Catalog) -> dict:
    """{"last_approved_version", "approved_at", "changes": [{field, label, before, after}]}. The approved version
    is the last history snapshot written before the last approval (no extra column needed)."""
    approved = (await session.execute(
        select(ReviewActionLog).where(ReviewActionLog.entity_type == ReviewEntity.CROP.value,
                                      ReviewActionLog.entity_id == crop.id,
                                      ReviewActionLog.action == ReviewAction.APPROVE.value)
        .order_by(ReviewActionLog.created_at.desc()).limit(1)
    )).scalar_one_or_none()
    if approved is None:
        return {"last_approved_version": None, "approved_at": None, "changes": []}
    base = (await session.execute(
        select(CropRegistrationHistory).where(CropRegistrationHistory.crop_registration_id == crop.id,
                                              CropRegistrationHistory.created_at <= approved.created_at)
        .order_by(CropRegistrationHistory.created_at.desc()).limit(1)
    )).scalar_one_or_none()
    if base is None:
        return {"last_approved_version": None, "approved_at": iso(approved.created_at), "changes": []}
    now, before = snapshot(crop, photo_ids), base.data_json or {}
    changes = []
    for field, label in DIFF_FIELDS:
        b, a = before.get(field), now.get(field)
        if field == "photo_ids":
            b, a = sorted(b or []), sorted(a or [])
        if b != a and not (b in (None, "") and a in (None, "")):
            changes.append({"field": field, "label": label, "before": _show(field, b, cat), "after": _show(field, a, cat)})
    return {"last_approved_version": base.version, "approved_at": iso(approved.created_at), "changes": changes}
