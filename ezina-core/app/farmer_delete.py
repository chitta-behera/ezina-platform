"""Testing only: delete a WhatsApp farmer and everything about them, so the same phone number can register again.

Removes the farmer, their organisation, crops and crop history, uploads (rows and stored files), ID photos and
selfies (rows and files), Ops review actions and WhatsApp decision notifications, buyer matches with their events,
messages and match notifications, pending match triggers, the conversation session and all WhatsApp messages of the
number. Works by phone number even when only a conversation session exists (registration not yet consented).

Allowed only while `CORE_ALLOW_FARMER_DELETE=true`. Rows are deleted in one transaction (under the farmer's advisory
lock, the one ezina-connect's flows take); files are deleted after the commit, best effort.
"""
from __future__ import annotations

import logging
import re
import uuid
from dataclasses import dataclass, field

from sqlalchemy import Select, delete, false, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.matching.models import Match, MatchEvent, MatchTrigger
from app.ops_views import mask_phone
from ezina_domain.database import advisory_xact_lock
from ezina_domain.models import (
    ConversationSession,
    CropRegistration,
    CropRegistrationHistory,
    Farmer,
    FarmerMatchNotification,
    FarmerOrganization,
    IdentityDocument,
    Media,
    Message,
    ReviewActionLog,
    ReviewNotification,
)

log = logging.getLogger("ezina.core.farmer_delete")

LABELS = {
    "farmer": "Farmer record", "organisation": "Organisation details", "crops": "Crops", "crop_history": "Crop history",
    "uploads": "Uploaded files (photos, certificates)", "identity_files": "ID photos and selfies",
    "review_actions": "Ops review decisions", "review_notifications": "Decision WhatsApp notifications",
    "matches": "Buyer matches", "match_events": "Match history", "match_notifications": "Match WhatsApp notifications",
    "match_triggers": "Pending matching work", "conversation": "WhatsApp conversation state",
    "messages": "WhatsApp messages",
}


class DeleteDisabled(Exception):
    pass


def phone_e164(raw: str) -> str:
    digits = re.sub(r"\D", "", raw or "")
    return f"+{digits}" if digits else ""


@dataclass
class Target:
    phone: str
    farmer: Farmer | None
    crop_ids: list[uuid.UUID] = field(default_factory=list)
    match_ids: list[uuid.UUID] = field(default_factory=list)

    @property
    def name(self) -> str | None:
        return self.farmer.full_name if self.farmer else None


async def find(session: AsyncSession, *, phone: str | None = None, farmer_id: uuid.UUID | None = None) -> Target | None:
    """The farmer (by id or phone) and their crop / match ids; None when neither a farmer nor a conversation exists."""
    farmer = None
    if farmer_id is not None:
        farmer = await session.get(Farmer, farmer_id)
        if farmer is None:
            return None
        phone = farmer.wa_id
    else:
        phone = phone_e164(phone or "")
        if not phone:
            return None
        farmer = (await session.execute(select(Farmer).where(Farmer.wa_id == phone))).scalar_one_or_none()
    if farmer is None:
        has_session = (await session.execute(
            select(ConversationSession.id).where(ConversationSession.phone == phone))).first()
        if not has_session:
            return None
        return Target(phone=phone, farmer=None)
    crop_ids = list((await session.execute(
        select(CropRegistration.id).where(CropRegistration.farmer_id == farmer.id))).scalars())
    match_ids = list((await session.execute(select(Match.id).where(Match.farmer_id == farmer.id))).scalars())
    return Target(phone=phone, farmer=farmer, crop_ids=crop_ids, match_ids=match_ids)


def _statements(t: Target) -> dict[str, tuple[type, list]]:
    """What is deleted, per label: (model, where-clauses). Ordered children first."""
    fid = t.farmer.id if t.farmer else None
    crops, matches = t.crop_ids, t.match_ids
    never = [false()]
    out: dict[str, tuple[type, list]] = {
        "match_events": (MatchEvent, [MatchEvent.match_id.in_(matches)] if matches else never),
        "match_notifications": (FarmerMatchNotification, [FarmerMatchNotification.farmer_id == fid] if fid else never),
        "matches": (Match, [Match.farmer_id == fid] if fid else never),
        "match_triggers": (MatchTrigger, [or_(
            (MatchTrigger.entity_type == "farmer") & (MatchTrigger.entity_id == fid),
            (MatchTrigger.entity_type == "crop") & MatchTrigger.entity_id.in_(crops or [uuid.uuid4()]))] if fid else never),
        "review_notifications": (ReviewNotification, [or_(
            (ReviewNotification.entity_type == "farmer") & (ReviewNotification.entity_id == fid),
            (ReviewNotification.entity_type == "crop") & ReviewNotification.entity_id.in_(crops or [uuid.uuid4()]))]
            if fid else never),
        "review_actions": (ReviewActionLog, [or_(
            (ReviewActionLog.entity_type == "farmer") & (ReviewActionLog.entity_id == fid),
            (ReviewActionLog.entity_type == "crop") & ReviewActionLog.entity_id.in_(crops or [uuid.uuid4()]))]
            if fid else never),
        "uploads": (Media, [or_(
            (Media.owner_type == "farmer") & (Media.owner_id == fid),
            (Media.owner_type == "crop") & Media.owner_id.in_(crops or [uuid.uuid4()]))] if fid else never),
        "crop_history": (CropRegistrationHistory,
                         [CropRegistrationHistory.crop_registration_id.in_(crops)] if crops else never),
        "crops": (CropRegistration, [CropRegistration.farmer_id == fid] if fid else never),
        "identity_files": (IdentityDocument, [IdentityDocument.farmer_id == fid] if fid else never),
        "organisation": (FarmerOrganization, [FarmerOrganization.farmer_id == fid] if fid else never),
        "conversation": (ConversationSession, [or_(ConversationSession.phone == t.phone,
                                                   *([ConversationSession.farmer_id == fid] if fid else []))]),
        "messages": (Message, [or_(Message.wa_id == t.phone, *([Message.farmer_id == fid] if fid else []))]),
        "farmer": (Farmer, [Farmer.id == fid] if fid else never),
    }
    return out


async def counts(session: AsyncSession, t: Target) -> dict[str, int]:
    out = {}
    for label, (model, where) in _statements(t).items():
        q: Select = select(func.count()).select_from(model).where(*where)
        out[label] = (await session.execute(q)).scalar_one()
    return out


async def delete_rows(session: AsyncSession, t: Target) -> tuple[dict[str, int], list[str], list[str]]:
    """Deletes every row; returns the counts and the storage keys of uploads and of identity files (delete the files
    after the commit with `remove_files`)."""
    await advisory_xact_lock(session, f"farmer:{t.phone}")
    stm = _statements(t)
    media_keys = list((await session.execute(select(Media.storage_key).where(*stm["uploads"][1]))).scalars())
    identity_keys = list((await session.execute(
        select(IdentityDocument.storage_key).where(*stm["identity_files"][1]))).scalars())
    found = await counts(session, t)
    if t.farmer is not None:  # ID rows point at each other (face check): clear first
        await session.execute(update(IdentityDocument).where(IdentityDocument.farmer_id == t.farmer.id)
                              .values(face_compared_id_document_id=None))
    for model, where in stm.values():
        await session.execute(delete(model).where(*where).execution_options(synchronize_session=False))
    session.expunge_all()
    return found, media_keys, identity_keys


async def remove_files(c, media_keys: list[str], identity_keys: list[str]) -> int:
    """Best effort; returns how many files could not be deleted (logged, never their keys' content)."""
    failed = 0
    for storage, keys in ((c.media, media_keys), (c.identity, identity_keys)):
        for key in keys:
            try:
                await storage.delete(key)
            except Exception as e:  # a missing file is fine; anything else is logged
                failed += 1
                log.warning("file not deleted", extra={"error": type(e).__name__})
    return failed


async def delete_farmer(c, *, phone: str | None = None, farmer_id: uuid.UUID | None = None,
                        by: str = "cli") -> dict | None:
    """The whole deletion in its own transaction. None when there is nothing for that number / id."""
    if not c.settings.core_allow_farmer_delete:
        raise DeleteDisabled("Deleting farmers is turned off (set CORE_ALLOW_FARMER_DELETE=true, for testing only).")
    async with c.db.sessionmaker() as session, session.begin():
        t = await find(session, phone=phone, farmer_id=farmer_id)
        if t is None:
            return None
        name, target_phone = t.name, t.phone
        found, media_keys, identity_keys = await delete_rows(session, t)
    failed = await remove_files(c, media_keys, identity_keys)
    log.warning("farmer deleted (testing)", extra={"phone": mask_phone(target_phone), "by": by,
                                                   "rows": sum(found.values()), "files_failed": failed})
    return {"phone": target_phone, "name": name, "counts": found, "files_not_deleted": failed}
