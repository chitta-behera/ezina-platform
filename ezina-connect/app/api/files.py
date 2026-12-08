"""Uploaded files for the Ops review: signed, short-lived links that an <img> / <iframe> can load.

The admin API (X-API-Key) puts a link on every file it lists. The link carries an expiry and an HMAC signature made
with ADMIN_API_KEY, so the browser can load it without the header; a request with a valid X-API-Key works too.
Images and PDFs are served with their real type (read from the bytes when the stored type is not one of them) and
`Content-Disposition: inline`; anything else is sent as a download (application/octet-stream, attachment).
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import time
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_container, get_session
from app.config import Settings
from app.models import IdentityDocument, Media
from app.services.container import Container
from app.services.file_types import EXTENSION, IMAGE_TYPES, PDF, preview_kind, sniff_mime

log = logging.getLogger("ezina.files")
router = APIRouter(prefix="/api/admin/files", tags=["admin"])
FileKind = Literal["media", "identity"]


def _signature(key: str, kind: str, file_id: str, exp: int) -> str:
    return hmac.new(key.encode(), f"{kind}:{file_id}:{exp}".encode(), hashlib.sha256).hexdigest()


def file_link(settings: Settings, kind: FileKind, file_id: uuid.UUID, mime: str | None) -> dict:
    """{"url", "preview", "expires_at"} for the admin API. preview: image | pdf | download."""
    key = settings.admin_api_key.get_secret_value()
    exp = int(time.time()) + settings.admin_file_url_ttl_seconds
    url = f"/api/admin/files/{kind}/{file_id}?exp={exp}&sig={_signature(key, kind, str(file_id), exp)}"
    return {"url": url, "preview": preview_kind(mime), "expires_at": exp}


def _authorised(c: Container, kind: str, file_id: uuid.UUID, exp: int | None, sig: str | None, x_api_key: str | None) -> None:
    key = c.settings.admin_api_key.get_secret_value()
    if not key:  # fail closed, like the rest of the admin API
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "admin API disabled: ADMIN_API_KEY not set")
    if x_api_key and hmac.compare_digest(x_api_key.encode(), key.encode()):
        return
    if exp is None or not sig:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid API key")
    if exp < time.time():
        raise HTTPException(status.HTTP_403_FORBIDDEN, "link expired: reload the farmer or crop to get a new one")
    if not hmac.compare_digest(sig, _signature(key, kind, str(file_id), exp)):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "invalid link")


@router.get("/{kind}/{file_id}")
async def get_file(
    kind: FileKind,
    file_id: uuid.UUID,
    exp: int | None = Query(None),
    sig: str | None = Query(None),
    x_api_key: str | None = Header(default=None),
    session: AsyncSession = Depends(get_session),
    c: Container = Depends(get_container),
):
    _authorised(c, kind, file_id, exp, sig, x_api_key)
    if kind == "media":
        row = await session.get(Media, file_id)
        storage, stored_mime, key = c.storage, row.mime_type if row else None, row.storage_key if row else None
    else:
        row = await session.get(IdentityDocument, file_id)
        storage, stored_mime, key = c.identity.storage, row.mime_type if row else None, row.storage_key if row else None
    if row is None or not key:
        raise HTTPException(404, "file not found")
    try:
        data = await storage.get(key)
    except Exception as e:
        log.warning("stored file not readable", extra={"kind": kind, "file": str(file_id), "error": type(e).__name__})
        raise HTTPException(404, "file not found in storage") from e
    if kind == "identity":
        log.info("identity file viewed", extra={"file": str(file_id), "doc_kind": row.kind})
    # the stored type when it is one we show; else the type read from the bytes (older rows, generic types)
    mime = stored_mime if stored_mime in (*IMAGE_TYPES, PDF) else sniff_mime(data)
    headers = {"X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=300"}
    if mime in (*IMAGE_TYPES, PDF):
        headers["Content-Disposition"] = f'inline; filename="{kind}-{file_id}.{EXTENSION[mime]}"'
        return Response(content=data, media_type=mime, headers=headers)
    headers["Content-Disposition"] = f'attachment; filename="{kind}-{file_id}.bin"'
    return Response(content=data, media_type="application/octet-stream", headers=headers)
