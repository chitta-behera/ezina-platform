"""Identity images (ID document photos, selfies): download, Python checks, private storage, deletion.

Python decides whether an image is acceptable: the type read from the bytes (never WhatsApp's mime_type or the file
name), size, a minimum resolution that only rejects images too small to read (IDENTITY_MIN_IMAGE_PX, shorter side;
the second too-small upload is accepted anyway) and a SHA-256 that no earlier identity image (from any farmer) has used. No model looks at the image here. The images are stored in a
separate private bucket/prefix and are never given to Claude, never linked by URL and never captioned.
"""
from __future__ import annotations

import asyncio
import hashlib
import io
import logging
import uuid
from datetime import datetime

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.database import utcnow
from app.enums import FaceCheckStatus, IdentityDocStatus, IdentityKind, NameCheckStatus
from app.models import IdentityDocument
from app.services import name_match
from app.services.doc_extract_service import DocExtractService
from app.services.file_types import EXTENSION, JPEG, PDF, PNG, WEBP, sniff_mime
from app.services.face_verify_service import (
    FaceResult,
    FaceVerifyError,
    FaceVerifyService,
    classify,
    pdf_first_page_png,
)
from app.services.storage_service import StorageBackend
from app.services.whatsapp_service import WhatsAppError, WhatsAppService
from app.workflows import messages as M

log = logging.getLogger("ezina.identity")
_PIL_MIME = {"JPEG": JPEG, "PNG": PNG, "WEBP": WEBP}


class IdentityRejected(Exception):
    """The image cannot be used. `user_message` is the one thing the farmer should fix."""

    def __init__(self, reason: str, user_message: str, counts_as_attempt: bool = True):
        super().__init__(reason)
        self.reason, self.user_message, self.counts_as_attempt = reason, user_message, counts_as_attempt


def _what(kind: IdentityKind) -> str:
    return "your face" if kind == IdentityKind.SELFIE else "the ID card"


def image_size(data: bytes) -> tuple[int, int] | None:
    """(width, height) of an image, or None when it cannot be opened."""
    from PIL import Image

    try:
        with Image.open(io.BytesIO(data)) as img:
            return img.size
    except Exception:
        return None


def webp_to_png(data: bytes) -> bytes:
    """ezina_id_verify reads JPEG and PNG only: a WebP identity image is stored as PNG."""
    from PIL import Image

    with Image.open(io.BytesIO(data)) as img:
        buf = io.BytesIO()
        img.convert("RGB").save(buf, format="PNG")
    return buf.getvalue()


def inspect_image(data: bytes, mime: str, kind: IdentityKind, min_px: int, *, allow_low_res: bool = False) -> dict:
    """Python-only quality checks on the bytes. Returns the check results, or raises IdentityRejected.

    Only an image whose shorter side is below `min_px` is refused as too small to read, and only while
    `allow_low_res` is False (the second too-small upload is accepted: the ID is optional and Ops review it)."""
    if mime == "application/pdf":
        if not data.startswith(b"%PDF-"):
            raise IdentityRejected("unreadable", "I couldn't open that file. Please send a clear photo of the ID instead.")
        return {"mime": mime, "resolution_checked": False}
    from PIL import Image  # Pillow: reads the dimensions only

    try:
        with Image.open(io.BytesIO(data)) as img:
            fmt, (w, h) = img.format, img.size
    except Exception:
        raise IdentityRejected("unreadable", "I couldn't open that photo. Please take a new photo and send it again.")
    if _PIL_MIME.get(fmt or "") != mime:
        raise IdentityRejected("unreadable", "I couldn't open that photo. Please take a new photo and send it again.")
    low = min(w, h) < min_px
    if low and not allow_low_res:
        raise IdentityRejected(
            "low_resolution",
            M.ID_TOO_SMALL if kind != IdentityKind.SELFIE else
            "That selfie is too small to see. Please take it again with your front camera, in good light, with your "
            "face filling most of the screen.",
        )
    out = {"mime": mime, "width": w, "height": h, "min_px": min_px, "resolution_checked": True}
    if low:
        out["low_resolution"] = True  # accepted on the second try; OCR / Ops decide whether it is readable
    return out


class IdentityService:
    def __init__(self, settings: Settings, whatsapp: WhatsAppService, storage: StorageBackend):
        self.s, self.wa, self.storage = settings, whatsapp, storage

    async def ingest(
        self,
        session: AsyncSession,
        *,
        farmer_id: uuid.UUID,
        country: str | None,
        kind: IdentityKind,
        id_document_type: str | None,
        media_id: str,
        attempt: int,
        challenge: int | None = None,
        challenge_issued_at: datetime | None = None,
        allow_low_res: bool = False,
        message_type: str | None = None,
    ) -> IdentityDocument:
        existing = (
            await session.execute(select(IdentityDocument).where(IdentityDocument.wa_media_id == media_id))
        ).scalar_one_or_none()
        if existing:  # idempotent when a message is re-processed after a restart
            return existing

        # an ID may arrive as a photo, as an image sent as a Document, or as a PDF; a selfie as a photo (any image type)
        allowed = {JPEG, PNG, WEBP} | ({PDF} if kind != IdentityKind.SELFIE else set())
        try:
            meta = await self.wa.get_media_meta(media_id)
            if int(meta.get("file_size") or 0) > self.s.identity_max_bytes:
                raise IdentityRejected("size", "That file is too large. Please send a smaller photo.")
            data = await self.wa.download_media(meta["url"])  # the full-size file by its media id, never a thumbnail
        except WhatsAppError as e:
            log.error("identity media download failed", extra={"error": str(e)[:200]})
            raise IdentityRejected("download", "Sorry, I couldn't receive that. Please send it again.", False) from e
        reported = (meta.get("mime_type") or "").lower().split(";")[0].strip()
        mime = sniff_mime(data)  # the real type, from the bytes
        size = image_size(data) if mime in (JPEG, PNG, WEBP) else None
        log.info("identity upload received", extra={
            "kind": kind.value, "message_type": message_type, "mime": mime, "reported_mime": reported,
            "bytes": len(data), "width": size[0] if size else None, "height": size[1] if size else None,
            "attempt": attempt})
        if len(data) > self.s.identity_max_bytes:
            raise IdentityRejected("size", "That file is too large. Please send a smaller photo.")
        if mime not in allowed:
            raise IdentityRejected("mime", (
                "Sorry, I can only accept a photo. Please take a new selfie with your front camera."
                if kind == IdentityKind.SELFIE else M.ID_SEND_PHOTO))
        try:
            if mime == PDF:
                # ezina_id_verify reads JPEG and PNG only: an ID sent as a PDF is stored as a PNG of its first page,
                # rendered large enough to read, so the name and face checks run on it exactly as on a photo
                data, mime = await asyncio.to_thread(pdf_first_page_png, data), PNG
            elif mime == WEBP:
                data, mime = await asyncio.to_thread(webp_to_png, data), PNG
        except Exception as e:
            log.info("identity file could not be converted", extra={"reason": type(e).__name__})
            raise IdentityRejected("unreadable", "I couldn't open that file. Please send a clear photo of the ID instead.") from e

        quality = inspect_image(data, mime, kind, self.s.identity_min_image_px, allow_low_res=allow_low_res)
        log.info("identity image checked", extra={
            "kind": kind.value, "width": quality.get("width"), "height": quality.get("height"),
            "low_resolution": bool(quality.get("low_resolution")), "bytes": len(data), "mime": mime})
        digest = hashlib.sha256(data).hexdigest()
        same = (await session.execute(select(IdentityDocument).where(IdentityDocument.sha256 == digest))).scalars().first()
        if same is not None:
            own = same.farmer_id == farmer_id and same.kind == kind.value
            replaced = same.status in (IdentityDocStatus.REJECTED.value, IdentityDocStatus.SUPERSEDED.value)
            if own and kind != IdentityKind.SELFIE and same.status == IdentityDocStatus.REJECTED.value:
                # a leftover from before unreadable IDs were deleted: the farmer's own rejected upload of this photo
                await self.discard(session, same)
            elif own and replaced:
                # the farmer's own earlier photo of this kind that was replaced or rejected (an ID after [Upload another
                # ID], a selfie after a problem) may be sent again: the old row keeps its data but gives up the hash
                await self.release_hash(session, same)
            else:  # another farmer's photo, or the farmer's current accepted one
                log.warning("identity image refused: photo already used", extra={
                    "kind": kind.value, "same_farmer": same.farmer_id == farmer_id, "earlier_kind": same.kind,
                    "earlier_status": same.status})
                raise IdentityRejected("duplicate", "That photo has already been used. Please take a new photo now.")

        key = f"identity/{farmer_id}/{kind.value.lower()}/{uuid.uuid4()}.{EXTENSION[mime]}"
        await self.storage.put(key, data, mime)
        doc = IdentityDocument(
            farmer_id=farmer_id, country=country, kind=kind.value, id_document_type=id_document_type,
            wa_media_id=media_id, storage_key=key, mime_type=mime, size_bytes=len(data), sha256=digest,
            challenge=(f"{challenge} fingers" if challenge else None), challenge_issued_at=challenge_issued_at,
            quality_result=quality, attempt=attempt, status=IdentityDocStatus.ACCEPTED.value,
        )
        try:
            async with session.begin_nested():
                await self.supersede(session, farmer_id, kind)
                session.add(doc)
        except IntegrityError as e:
            await self.storage.delete(key)
            clash = (await session.execute(select(IdentityDocument.id).where(IdentityDocument.sha256 == digest))).first()
            log.error("identity image not saved: integrity error", extra={
                "kind": kind.value, "hash_clash": clash is not None, "error": str(getattr(e, "orig", e))[:200]})
            if clash is not None:  # another upload of the same image won the race on the unique hash
                raise IdentityRejected("duplicate", "That photo has already been used. Please take a new photo now.")
            raise IdentityRejected("save_failed", "Sorry, I couldn't save that photo. Please send it again.") from e
        await session.flush()
        log.info("identity image accepted", extra={"kind": kind.value, "bytes": len(data), "attempt": attempt})
        return doc

    async def release_hash(self, session: AsyncSession, doc: IdentityDocument) -> None:
        """A replaced or rejected image gives up its unique hash so the farmer can send the same photo again; the row
        (status, results, attempt counts) stays for the review."""
        doc.sha256 = f"replaced:{uuid.uuid4().hex}"
        await session.flush()

    async def discard(self, session: AsyncSession, doc: IdentityDocument) -> None:
        """Remove an unusable upload (e.g. no name could be read): the stored image and the row, so the farmer can
        send a new photo (even the same one) and no unusable personal data is kept."""
        try:
            await self.storage.delete(doc.storage_key)
        except Exception as e:  # the row still goes: a leftover file is reported, never blocks the farmer
            log.warning("discarded identity image not deleted", extra={"error": type(e).__name__})
        await session.delete(doc)
        await session.flush()

    # ------------------------------------------------------------------ name check (advisory, ID_FRONT only)
    async def extract_name(self, doc: IdentityDocument, extract: DocExtractService) -> NameCheckStatus:
        """OCR the stored ID front (one AWS call) and keep, in memory only, what the comparison needs.

        SKIPPED when the check is off; ERROR when the image could not be read, the OCR failed or read (almost)
        nothing (the farmer is not blocked: operations review it); NOT_FOUND with `doc.name_check_reason` =
        "unsupported_file" when the file is not a usable JPEG/PNG (the farmer is asked for a clear photo); otherwise
        PENDING, with `extracted_name` set when Layer 2 found the printed name, waiting for compare_name().
        """
        doc.name_check_status, doc.extracted_name, doc.name_match_score = NameCheckStatus.PENDING.value, None, None
        doc.name_extract_method = doc.name_extract_confidence = doc.name_match_detail = None
        doc.name_check_reason = None  # not a column: read once by the conversation in this same turn
        doc.ocr = None  # not a column: the OCR result of this turn (words in memory only)
        if not extract.available:
            doc.name_check_status = NameCheckStatus.SKIPPED.value
            return NameCheckStatus.SKIPPED
        try:
            data = await self.storage.get(doc.storage_key)
        except Exception as e:  # the stored image could not be read (S3 AccessDenied, missing key...): never block
            doc.name_check_status, doc.name_checked_at = NameCheckStatus.ERROR.value, utcnow()
            doc.name_match_detail = {"reason": "storage_" + type(e).__name__}
            self._log_name(doc, None, NameCheckStatus.ERROR, error="storage_" + type(e).__name__)
            return NameCheckStatus.ERROR
        out = await extract.read(country=doc.country, id_document_type=doc.id_document_type, data=data)
        doc.ocr = out
        doc.name_check_status, doc.name_check_reason = out.status.value, out.reason
        if out.status == NameCheckStatus.SKIPPED:
            return NameCheckStatus.SKIPPED
        doc.name_checked_at = utcnow()
        if out.status != NameCheckStatus.PENDING:  # ERROR, or NOT_FOUND for an unusable file
            doc.name_match_detail = {"reason": out.reason, "ocr_lines": out.ocr_lines}
            self._log_name(doc, out, out.status, error=out.reason)
            doc.name_check_status = NameCheckStatus.ERROR.value  # recorded as an error for the Ops review
            return NameCheckStatus.ERROR
        doc.extracted_name, doc.name_extract_method, doc.name_extract_confidence = out.name, out.method, out.confidence
        return NameCheckStatus.PENDING

    def compare_name(self, doc: IdentityDocument, given_name: str | None) -> NameCheckStatus:
        """Compare the farmer's name with this turn's OCR result (no API call). Advisory: never verifies anyone.

        Layer 1 (tokens over all the OCR text) always counts; Layer 2 (the printed name field) counts when it was
        found. The stronger result is kept. ERROR when there is no OCR text to compare with (call extract_name first).
        """
        out = getattr(doc, "ocr", None)
        layer1 = name_match.token_match(given_name, out.ocr_words if out else None)
        layer2 = score2 = None
        if doc.extracted_name:
            layer2, score2 = name_match.compare(given_name, doc.extracted_name, threshold=self.s.name_match_threshold,
                                                partial=self.s.name_partial_threshold)
            if layer2 not in (NameCheckStatus.MATCHED, NameCheckStatus.PARTIAL, NameCheckStatus.MISMATCH):
                layer2 = None
        status = name_match.best(layer1.status, layer2) or NameCheckStatus.ERROR
        score = max(layer1.score, score2 or 0.0) if status != NameCheckStatus.ERROR else None
        doc.name_check_status, doc.name_match_score, doc.name_checked_at = status.value, score, utcnow()
        doc.name_match_detail = {
            "decided_by": "error" if status == NameCheckStatus.ERROR else
                          ("printed_name" if layer2 == status and layer1.status != status else "all_text"),
            "tokens_matched": list(layer1.found), "tokens_total": layer1.total, "all_text_status": layer1.status.value,
            "all_text_score": layer1.score, "printed_name_status": layer2.value if layer2 else None,
            "printed_name_score": score2, "ocr_lines": out.ocr_lines if out else 0,
        }
        self._log_name(doc, out, status, score=score, layer1=layer1, layer2=layer2)
        return status

    @staticmethod
    def _log_name(doc: IdentityDocument, out, status: NameCheckStatus, *, score: float | None = None,
                  layer1=None, layer2=None, error: str | None = None) -> None:
        """One line per ID name check: counts, sizes and a masked name only (never an ID number or OCR text)."""
        log.info("id name check", extra={
            "doc": str(doc.id), "country": doc.country, "doc_type": doc.id_document_type,
            "image_bytes": out.image_bytes if out else None,
            "image_size": f"{out.width}x{out.height}" if out and out.width else None,
            "ocr_lines": out.ocr_lines if out else None, "ocr_ms": out.ms if out else None,
            "name_candidate": name_match.mask_name(doc.extracted_name) if doc.extracted_name else None,
            "name_method": doc.name_extract_method, "status": status.value, "score": score,
            "tokens_found": len(layer1.found) if layer1 else None, "tokens_total": layer1.total if layer1 else None,
            "printed_name_status": layer2.value if layer2 else None, "error": error,
        })

    async def face_attempts(self, session: AsyncSession, farmer_id: uuid.UUID) -> int:
        """Failed face checks so far: the running total kept on the farmer's SELFIE rows (superseded ones included)."""
        top = (
            await session.execute(
                select(func.max(IdentityDocument.face_check_attempts)).where(
                    IdentityDocument.farmer_id == farmer_id, IdentityDocument.kind == IdentityKind.SELFIE.value
                )
            )
        ).scalar_one_or_none()
        return int(top or 0)

    # ------------------------------------------------------------------ face check (advisory, SELFIE only)
    @staticmethod
    def _set_face(selfie: IdentityDocument, status: FaceCheckStatus, result: FaceResult | None = None,
                  error: str | None = None) -> FaceCheckStatus:
        """Record the outcome on the selfie row. Only the listed fields are kept; the raw response never is."""
        r = result or FaceResult()
        selfie.face_check_status = status.value
        selfie.face_verified, selfie.face_similarity, selfie.face_threshold = r.verified, r.similarity, r.threshold
        selfie.face_confidence_band, selfie.face_liveness_passed = r.confidence_band, r.liveness_passed
        selfie.face_found_id, selfie.face_found_selfie = r.face_found_id, r.face_found_selfie
        selfie.face_selfie_quality_ok = r.selfie_quality_ok
        selfie.face_model, selfie.face_processing_ms = r.model, r.processing_ms  # face_distance/face_detector: legacy, not written
        selfie.face_warnings = r.warnings or None
        selfie.face_error_message = error or r.error
        selfie.face_checked_at = utcnow()
        return status

    async def face_check(
        self, selfie: IdentityDocument, id_doc: IdentityDocument | None, verify: FaceVerifyService
    ) -> FaceCheckStatus:
        """Compare the selfie with the ID front's photo and keep the outcome on the selfie row.

        SKIPPED when the check is off or a PDF ID cannot be turned into an image; PENDING_ID when there is no
        accepted ID front yet (it runs when one is accepted); ERROR when the API could not be used (the farmer is
        never blocked; operations review it). Otherwise MATCHED / MISMATCH / NO_FACE_ID / NO_FACE_SELFIE /
        LIVENESS_FAILED, as interpreted by `classify`. Never verifies anyone.
        """
        selfie.face_compared_id_document_id = id_doc.id if id_doc is not None else None
        if not verify.available:
            return self._set_face(selfie, FaceCheckStatus.SKIPPED)
        if id_doc is None:
            return self._set_face(selfie, FaceCheckStatus.PENDING_ID)
        try:
            id_bytes, id_mime = await self.storage.get(id_doc.storage_key), id_doc.mime_type
            selfie_bytes = await self.storage.get(selfie.storage_key)
        except Exception as e:  # the stored image could not be read: never block the farmer
            log.warning("face check error: flagged for operations review", extra={"reason": type(e).__name__})
            return self._set_face(selfie, FaceCheckStatus.ERROR, error=type(e).__name__)
        if id_mime == "application/pdf":  # the API takes images: send the first page
            try:
                id_bytes, id_mime = await asyncio.to_thread(pdf_first_page_png, id_bytes), "image/png"
            except Exception as e:
                log.warning("face check skipped: PDF could not be converted", extra={"reason": type(e).__name__})
                return self._set_face(selfie, FaceCheckStatus.SKIPPED, error="pdf_conversion_failed")
        try:
            result = await verify.verify(
                id_image=id_bytes, id_mime=id_mime, selfie_image=selfie_bytes, selfie_mime=selfie.mime_type
            )
        except FaceVerifyError as e:
            log.warning("face check error: flagged for operations review", extra={"reason": e.reason})
            return self._set_face(selfie, FaceCheckStatus.ERROR, error=e.reason)
        status = classify(result)
        if status == FaceCheckStatus.ERROR:
            log.warning("face check error: flagged for operations review", extra={"reason": "api_error_or_no_verdict"})
        log.info("face check result", extra={"status": status.value})
        return self._set_face(selfie, status, result)

    async def supersede(self, session: AsyncSession, farmer_id: uuid.UUID, kind: IdentityKind) -> None:
        """Replace earlier images. A new ID (front or back) deletes the farmer's old ID images and rows (the stored
        file included, so no outdated personal data is kept); a new selfie marks the earlier ACCEPTED selfie SUPERSEDED."""
        if kind in (IdentityKind.ID_FRONT, IdentityKind.ID_BACK):
            old = (await session.execute(select(IdentityDocument).where(
                IdentityDocument.farmer_id == farmer_id,
                IdentityDocument.kind.in_([IdentityKind.ID_FRONT.value, IdentityKind.ID_BACK.value]),
            ))).scalars().all()
            for r in old:
                await self.discard(session, r)
            return
        rows = (
            await session.execute(
                select(IdentityDocument).where(
                    IdentityDocument.farmer_id == farmer_id,
                    IdentityDocument.kind == kind.value,
                    IdentityDocument.status == IdentityDocStatus.ACCEPTED.value,
                )
            )
        ).scalars().all()
        for r in rows:
            r.status = IdentityDocStatus.SUPERSEDED.value
            r.sha256 = f"replaced:{uuid.uuid4().hex}"  # the same selfie may be sent again (it gets the same result)

    async def accepted(self, session: AsyncSession, farmer_id: uuid.UUID) -> dict[str, IdentityDocument]:
        """Latest ACCEPTED document per kind."""
        rows = (
            await session.execute(
                select(IdentityDocument)
                .where(IdentityDocument.farmer_id == farmer_id, IdentityDocument.status == IdentityDocStatus.ACCEPTED.value)
                .order_by(IdentityDocument.created_at)
            )
        ).scalars().all()
        return {r.kind: r for r in rows}

    async def delete_all(self, session: AsyncSession, farmer_id: uuid.UUID) -> int:
        """Hard-delete a farmer's identity images from storage and their rows (cancellation, data deletion)."""
        rows = (
            await session.execute(select(IdentityDocument).where(IdentityDocument.farmer_id == farmer_id))
        ).scalars().all()
        for r in rows:
            await self.storage.delete(r.storage_key)
        if rows:
            await session.execute(delete(IdentityDocument).where(IdentityDocument.farmer_id == farmer_id))
        return len(rows)
