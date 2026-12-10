"""The real type of an uploaded file, read from its first bytes (magic number), never from the WhatsApp message type,
the MIME type WhatsApp reports or the file name (a .JPG sent as a Document can arrive as application/octet-stream).
"""
from __future__ import annotations

JPEG, PNG, WEBP, PDF = "image/jpeg", "image/png", "image/webp", "application/pdf"
EXTENSION = {JPEG: "jpg", PNG: "png", WEBP: "webp", PDF: "pdf"}
IMAGE_TYPES = (JPEG, PNG, WEBP)


def sniff_mime(data: bytes | None) -> str | None:
    """image/jpeg, image/png, image/webp or application/pdf from the bytes; None for anything else."""
    if not data:
        return None
    if data[:3] == b"\xff\xd8\xff":
        return JPEG
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return PNG
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return WEBP
    if data[:1024].lstrip(b"\x00\t\n\r ").startswith(b"%PDF-"):
        return PDF
    return None


def preview_kind(mime: str | None) -> str:
    """How the Ops dashboard shows a file: image, pdf, or a download link."""
    if mime in IMAGE_TYPES:
        return "image"
    if mime == PDF:
        return "pdf"
    return "download"
ALLOWED = (JPEG, PNG, WEBP, PDF)
