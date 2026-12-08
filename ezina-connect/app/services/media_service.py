"""Downloads WhatsApp media immediately (URLs are temporary), validates, stores, records a `media` row.

Crop photos and organisation certificates only. ID documents and selfies go through IdentityService (private storage).
"""
from __future__ import annotations

import hashlib
import logging
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.database import utcnow
from app.enums import MediaOwner, MediaPurpose
from app.models import Media
from app.services.file_types import EXTENSION, sniff_mime
from app.services.storage_service import StorageBackend
from app.services.whatsapp_service import WhatsAppError, WhatsAppService

log = logging.getLogger("ezina.media")


class MediaRejected(Exception):
    def __init__(self, reason: str, user_message: str):
        super().__init__(reason)
        self.user_message = user_message


class MediaService:
    def __init__(self, settings: Settings, whatsapp: WhatsAppService, storage: StorageBackend):
        self.s, self.wa, self.storage = settings, whatsapp, storage

    async def ingest(
        self,
        session: AsyncSession,
        *,
        owner_type: MediaOwner,
        owner_id: uuid.UUID,
        purpose: MediaPurpose,
        media_id: str,
        allowed_mime: tuple[str, ...] | None = None,
    ) -> Media:
        existing = (await session.execute(select(Media).where(Media.wa_media_id == media_id))).scalar_one_or_none()
        if existing:  # idempotent on re-processing
            return existing
        allowed = allowed_mime or self.s.allowed_image_mime
        what = "photo" if all(m.startswith("image/") for m in allowed) else "file"
        try:
            meta = await self.wa.get_media_meta(media_id)
            if int(meta.get("file_size") or 0) > self.s.max_media_bytes:
                raise MediaRejected("size", f"That {what} is too large. Please send a smaller one.")
            data = await self.wa.download_media(meta["url"])  # the full-size file, by its WhatsApp media id
        except WhatsAppError as e:
            log.error("media download failed", extra={"error": str(e)[:200]})
            raise MediaRejected("download", f"Sorry, I couldn't receive that {what}. Please try sending it again.") from e
        if len(data) > self.s.max_media_bytes:
            raise MediaRejected("size", f"That {what} is too large. Please send a smaller one.")
        # the type comes from the bytes: WhatsApp's mime_type (and a Document's extension) can be wrong or generic
        mime = sniff_mime(data)
        reported = (meta.get("mime_type") or "").lower().split(";")[0].strip()
        log.info("media received", extra={"purpose": purpose.value, "bytes": len(data), "mime": mime,
                                          "reported_mime": reported})
        if mime not in allowed:
            raise MediaRejected(
                "mime",
                "Sorry, I can only accept a photo (JPEG, PNG or WebP)." if what == "photo"
                else "Sorry, I can only accept a photo or a PDF.",
            )

        key = f"{owner_type.value}s/{owner_id}/{purpose.value}/{uuid.uuid4()}.{EXTENSION[mime]}"
        await self.storage.put(key, data, mime)
        row = Media(
            storage_key=key, mime_type=mime, size=len(data), owner_type=owner_type.value, owner_id=owner_id,
            purpose=purpose.value, wa_media_id=media_id, sha256=hashlib.sha256(data).hexdigest(),
        )
        session.add(row)
        await session.flush()
        return row

    async def soft_delete(self, session: AsyncSession, ids: list[uuid.UUID]) -> int:
        """Mark media deleted (replaced crop photos, deleted crops). The file is kept for the audit trail."""
        if not ids:
            return 0
        rows = (await session.execute(select(Media).where(Media.id.in_(ids), Media.deleted_at.is_(None)))).scalars().all()
        for r in rows:
            r.deleted_at = utcnow()
        return len(rows)

    async def hard_delete(self, session: AsyncSession, ids: list[uuid.UUID]) -> int:
        """Remove never-submitted uploads (a cancelled registration): the file and the row."""
        if not ids:
            return 0
        rows = (await session.execute(select(Media).where(Media.id.in_(ids)))).scalars().all()
        for r in rows:
            try:
                await self.storage.delete(r.storage_key)
            except Exception as e:  # a leftover file is reported, never blocks the farmer
                log.warning("media file not deleted", extra={"error": type(e).__name__})
            await session.delete(r)
        await session.flush()
        return len(rows)
