"""Crop registrations: master-list sync, the buyer-visibility rule, submit / edit / soft delete with history."""
from __future__ import annotations

import logging
import uuid

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import utcnow
from app.enums import ChangeType, CropStatus, FarmerStatus, MediaOwner, MediaPurpose
from app.models import Crop, CropRegistration, CropRegistrationHistory, CropVariety, Farmer, Media
from app.schemas.conversation import CropDraft
from app.workflows import crop_catalog, crop_flow

log = logging.getLogger("ezina.crops")

# Editing a crop in one of these statuses sends it back to the Ops review (and hides it from buyers until approved).
REVIEW_AGAIN = {CropStatus.APPROVED.value, CropStatus.REJECTED.value, CropStatus.NEEDS_INFO.value}


# ------------------------------------------------------------------ master data
async def sync_master(session: AsyncSession) -> None:
    """Upsert config/crops.yaml into crops / crop_varieties. Ids no longer listed become inactive (never deleted)."""
    catalog = crop_catalog.load()
    listed = {c.id for c in catalog}
    existing = {c.id: c for c in (await session.execute(select(Crop))).scalars().all()}
    for entry in catalog:
        row = existing.get(entry.id) or Crop(id=entry.id)
        row.names_by_locale, row.aliases = dict(entry.names), list(entry.aliases)
        row.active, row.sort_order = True, entry.sort_order
        session.add(row)
    for cid, row in existing.items():
        if cid not in listed:
            row.active = False
    await session.flush()
    varieties = {v.id: v for v in (await session.execute(select(CropVariety))).scalars().all()}
    listed_v = set()
    for entry in catalog:
        for i, var in enumerate(entry.varieties):
            listed_v.add(var.id)
            row = varieties.get(var.id) or CropVariety(id=var.id)
            row.crop_id, row.name, row.aliases, row.variety_type = entry.id, var.name, list(var.aliases), var.type
            row.names_by_locale, row.active, row.sort_order = {"en": var.name}, True, i
            session.add(row)
    for vid, row in varieties.items():
        if vid not in listed_v:
            row.active = False
    await session.flush()


# ------------------------------------------------------------------ the one buyer-visibility rule
def buyer_visible_crops() -> Select:
    """Crops that buyers may see or that may be used for matching: crop approved, farmer approved, neither deleted.

    Every buyer-facing or matching query must start from this statement.
    """
    return (
        select(CropRegistration)
        .join(Farmer, Farmer.id == CropRegistration.farmer_id)
        .where(
            CropRegistration.status == CropStatus.APPROVED.value,
            CropRegistration.deleted_at.is_(None),
            Farmer.status == FarmerStatus.APPROVED.value,
            Farmer.deleted_at.is_(None),
        )
    )


# ------------------------------------------------------------------ reading
async def farmer_crops(session: AsyncSession, farmer_id: uuid.UUID) -> list[CropRegistration]:
    return list((
        await session.execute(
            select(CropRegistration)
            .where(CropRegistration.farmer_id == farmer_id, CropRegistration.deleted_at.is_(None))
            .order_by(CropRegistration.created_at.desc())
        )
    ).scalars().all())


async def farmer_crop(session: AsyncSession, farmer_id: uuid.UUID, crop_id: str | uuid.UUID | None) -> CropRegistration | None:
    """A crop of this farmer that is not deleted (ownership is always checked here)."""
    try:
        cid = crop_id if isinstance(crop_id, uuid.UUID) else uuid.UUID(str(crop_id))
    except (TypeError, ValueError):
        return None
    crop = await session.get(CropRegistration, cid)
    if crop is None or crop.farmer_id != farmer_id or crop.deleted_at is not None:
        return None
    return crop


async def photos(session: AsyncSession, crop_id: uuid.UUID) -> list[Media]:
    return list((
        await session.execute(
            select(Media).where(
                Media.owner_type == MediaOwner.CROP.value, Media.owner_id == crop_id,
                Media.purpose == MediaPurpose.CROP_PHOTO.value, Media.deleted_at.is_(None),
            ).order_by(Media.created_at)
        )
    ).scalars().all())


async def is_locked(session: AsyncSession, crop: CropRegistration) -> bool:
    """True when the crop is linked to an active order or deal: no edit or delete. There are no orders or deals in
    Ezina Connect yet, so nothing is locked; add the check here when they exist."""
    return False


def snapshot(crop: CropRegistration, photo_ids: list[str] | None = None) -> dict:
    data = {c.name: getattr(crop, c.name) for c in CropRegistration.__table__.columns}
    out = {k: (v.isoformat() if hasattr(v, "isoformat") else str(v) if isinstance(v, uuid.UUID) else v)
           for k, v in data.items()}
    if photo_ids is not None:
        out["photo_ids"] = photo_ids
    return out


async def draft_from_crop(session: AsyncSession, crop: CropRegistration) -> CropDraft:
    return CropDraft(
        crop_id=crop.crop_id, latitude=crop.latitude, longitude=crop.longitude,
        location_accuracy=crop.location_accuracy, location_skipped=crop.latitude is None,
        area_value=crop.area_value, area_unit=crop.area_unit,
        variety_text=crop.variety_other_text, variety_id=crop.variety_id, variety_type=crop.variety_type,
        variety_unknown=crop.variety_unknown,
        variety_skipped=not (crop.variety_other_text or crop.variety_unknown),
        planting_month=crop.planting_month, harvest_month=crop.expected_harvest_month,
        qty_value=crop.expected_qty_value, qty_unit=crop.expected_qty_unit, kg_per_bag=crop.kg_per_bag,
        sale_value=crop.sale_qty_value,
        photo_ids=[str(m.id) for m in await photos(session, crop.id)],
    )


# ------------------------------------------------------------------ writing
def _apply(crop: CropRegistration, c: CropDraft) -> None:
    if not crop_flow.complete(c):
        raise ValueError("crop draft is not complete")
    crop.crop_id = c.crop_id
    crop.latitude, crop.longitude, crop.location_accuracy = c.latitude, c.longitude, c.location_accuracy
    crop.area_value, crop.area_unit, crop.area_hectares = c.area_value, c.area_unit, crop_flow.area_hectares(c)
    crop.variety_other_text = c.variety_text  # as typed (or the listed variety's name)
    crop.variety_id, crop.variety_type, crop.variety_unknown = c.variety_id, c.variety_type, c.variety_unknown
    crop.planting_month, crop.expected_harvest_month = c.planting_month, c.harvest_month
    crop.expected_qty_value, crop.expected_qty_unit = c.qty_value, c.qty_unit
    crop.kg_per_bag = c.kg_per_bag if c.qty_unit == "bag" else None
    crop.expected_qty_kg, crop.sale_qty_value, crop.sale_qty_kg = crop_flow.expected_kg(c), c.sale_value, crop_flow.sale_kg(c)
    if crop.sale_qty_kg > crop.expected_qty_kg:  # also a database constraint
        raise ValueError("sale quantity exceeds expected quantity")


async def _claim_photos(session: AsyncSession, crop_id: uuid.UUID, ids: list[str]) -> None:
    """The draft's photos (uploaded as the farmer's) now belong to the crop."""
    if not ids:
        return
    rows = (await session.execute(select(Media).where(Media.id.in_([uuid.UUID(i) for i in ids])))).scalars().all()
    for m in rows:
        m.owner_type, m.owner_id = MediaOwner.CROP.value, crop_id


def _history(session: AsyncSession, crop: CropRegistration, change: ChangeType, by: str, photo_ids: list[str]) -> None:
    session.add(CropRegistrationHistory(
        crop_registration_id=crop.id, version=crop.version, data_json=snapshot(crop, photo_ids),
        changed_by=by, change_type=change.value,
    ))


async def submit_new(session: AsyncSession, farmer: Farmer, c: CropDraft) -> CropRegistration:
    if farmer.status != FarmerStatus.APPROVED:  # server-side rule: only approved farmers register crops
        raise PermissionError("farmer is not approved")
    if len(c.photo_ids) != crop_flow.PHOTOS_REQUIRED:
        raise ValueError("a crop needs exactly 2 photos")
    crop = CropRegistration(farmer_id=farmer.id, status=CropStatus.PENDING_REVIEW.value, version=1,
                            submitted_at=utcnow())
    _apply(crop, c)
    session.add(crop)
    await session.flush()
    await _claim_photos(session, crop.id, c.photo_ids)
    _history(session, crop, ChangeType.SUBMIT, "farmer", c.photo_ids)
    await session.flush()
    return crop


async def save_edit(session: AsyncSession, crop: CropRegistration, c: CropDraft, media) -> bool:
    """Apply an edit. Returns True when the crop went back to pending_review (it was approved/rejected/needs_info)."""
    if await is_locked(session, crop):
        raise PermissionError("crop is locked by an active order")
    current = [str(m.id) for m in await photos(session, crop.id)]
    if c.replaced_photo_ids or set(c.photo_ids) != set(current):  # photos replaced: both together
        if len(c.photo_ids) != crop_flow.PHOTOS_REQUIRED:
            raise ValueError("a crop needs exactly 2 photos")
        old = [uuid.UUID(i) for i in current if i not in c.photo_ids]
        await media.soft_delete(session, old)
        await _claim_photos(session, crop.id, c.photo_ids)
    _apply(crop, c)
    back = crop.status in REVIEW_AGAIN
    crop.status = CropStatus.PENDING_REVIEW.value
    crop.review_note, crop.review_requested_fields = None, None
    crop.submitted_at = utcnow()
    crop.version += 1
    _history(session, crop, ChangeType.EDIT, "farmer", c.photo_ids)
    await session.flush()
    return back


async def soft_delete(session: AsyncSession, crop: CropRegistration, media) -> None:
    if await is_locked(session, crop):
        raise PermissionError("crop is locked by an active order")
    ids = [m.id for m in await photos(session, crop.id)]
    crop.deleted_at = utcnow()
    _history(session, crop, ChangeType.DELETE, "farmer", [str(i) for i in ids])
    await media.soft_delete(session, ids)
    await session.flush()
