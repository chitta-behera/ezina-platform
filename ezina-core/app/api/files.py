"""Buyer documents, for the buyer who uploaded them and for staff. Same-origin requests with the session cookie, so
an <img> or <iframe> in the console loads them. Images and PDFs inline with their real type; nothing else is stored."""
from __future__ import annotations

import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.container import Container
from app.deps import current_user, get_container, get_session
from app.file_types import EXTENSION, sniff_mime
from app.models import BuyerDocument, Role, User

log = logging.getLogger("ezina.core.files")
router = APIRouter(prefix="/api/files", tags=["files"])


@router.get("/buyer-documents/{doc_id}")
async def buyer_document(doc_id: uuid.UUID, user: User = Depends(current_user),
                         session: AsyncSession = Depends(get_session), c: Container = Depends(get_container)):
    doc = await session.get(BuyerDocument, doc_id)
    is_staff = user.role in (Role.ADMIN.value, Role.OPERATION.value)
    if doc is None or (doc.buyer_id != user.id and not is_staff) or (doc.deleted_at and not is_staff):
        raise HTTPException(404, "document not found")
    try:
        data = await c.storage.get(doc.storage_key)
    except (OSError, ValueError) as e:
        raise HTTPException(404, "document not found in storage") from e
    mime = sniff_mime(data) or "application/octet-stream"
    if is_staff:
        log.info("buyer document viewed", extra={"doc": str(doc.id), "by": str(user.id)})
    headers = {"X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store",
               "Content-Security-Policy": "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; sandbox"}
    if mime in EXTENSION:
        headers["Content-Disposition"] = f'inline; filename="{doc.kind}.{EXTENSION[mime]}"'
        if mime == "application/pdf":
            headers.pop("Content-Security-Policy")  # browsers' PDF viewers don't run inside a sandboxed CSP
        return Response(data, media_type=mime, headers=headers)
    headers["Content-Disposition"] = f'attachment; filename="{doc.kind}.bin"'
    return Response(data, media_type="application/octet-stream", headers=headers)
