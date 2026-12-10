"""Farmer and crop files for the Ops review: short-lived signed links (`ops_views.file_link`) that an <img> or <iframe>
in the console can load. The link alone is not enough: the request must also come from a signed-in admin or
operation user (session cookie). Images and PDFs are served inline with their real type (read from the bytes);
anything else as a download. Viewing an identity image is logged."""
from __future__ import annotations

import hmac
import logging
import time
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.admin_farmers import ops_staff
from app.container import Container
from app.deps import get_container, get_session
from app.models import User
from app.ops_views import signature, signing_key
from ezina_domain.file_types import EXTENSION, IMAGE_TYPES, PDF, sniff_mime
from ezina_domain.models import IdentityDocument, Media

log = logging.getLogger("ezina.core.files")
router = APIRouter(prefix="/api/admin/files", tags=["ops: files"])


@router.get("/{kind}/{file_id}")
async def get_file(
    kind: Literal["media", "identity"],
    file_id: uuid.UUID,
    exp: int | None = Query(None),
    sig: str | None = Query(None),
    user: User = Depends(ops_staff),
    session: AsyncSession = Depends(get_session),
    c: Container = Depends(get_container),
):
    if exp is None or not sig:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "invalid link")
    if exp < time.time():
        raise HTTPException(status.HTTP_403_FORBIDDEN, "link expired: reload the farmer or crop to get a new one")
    if not hmac.compare_digest(sig, signature(signing_key(c.settings), kind, str(file_id), exp)):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "invalid link")
    if kind == "media":
        row = await session.get(Media, file_id)
        storage, stored_mime, key = c.media, row.mime_type if row else None, row.storage_key if row else None
    else:
        row = await session.get(IdentityDocument, file_id)
        storage, stored_mime, key = c.identity, row.mime_type if row else None, row.storage_key if row else None
    if row is None or not key:
        raise HTTPException(404, "file not found")
    try:
        data = await storage.get(key)
    except Exception as e:  # missing file, unreadable path, S3 error
        log.warning("stored file not readable", extra={"kind": kind, "file": str(file_id), "error": type(e).__name__})
        raise HTTPException(404, "file not found in storage") from e
    if kind == "identity":
        log.info("identity file viewed", extra={"file": str(file_id), "doc_kind": row.kind, "by": str(user.id)})
    mime = sniff_mime(data) or (stored_mime if stored_mime in (*IMAGE_TYPES, PDF) else None)
    headers = {"X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"}
    if mime:
        headers["Content-Disposition"] = f'inline; filename="{kind}-{file_id}.{EXTENSION[mime]}"'
        if mime != PDF:
            headers["Content-Security-Policy"] = "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; sandbox"
        return Response(data, media_type=mime, headers=headers)
    headers["Content-Disposition"] = f'attachment; filename="{kind}-{file_id}.bin"'
    return Response(data, media_type="application/octet-stream", headers=headers)
