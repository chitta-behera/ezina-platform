"""Uploads (certificate, ID, selfie, crop photos): the type is read from the bytes and stored with the file. (The Ops
review that shows them — signed links, inline previews — is in ezina-core now and tested there.)"""
from __future__ import annotations

import io

import pytest
from PIL import Image

from app.models import IdentityDocument, Media
from app.services.file_types import preview_kind, sniff_mime
from app.workflows import messages as M
from tests.conftest import make_image


def pdf_bytes() -> bytes:
    buf = io.BytesIO()
    Image.open(io.BytesIO(make_image((1012, 638)))).save(buf, format="PDF", resolution=300)
    return buf.getvalue()


async def to_certificate(env):
    await env.register_until("name")
    await env.list_reply("opt_cooperative", "Cooperative / FPO")
    for t in (env.ADDRESS, "Njoro Dairy Coop"):
        await env.text(t)
    await env.list_reply("opt_cooperative_society", "Cooperative society")
    await env.button(M.BTN_SKIP, "Skip")
    await env.text("120")
    await env.text("Chairperson")
    assert await env.step() == "ORG_CERTIFICATE"


# ------------------------------------------------------------------ the type comes from the bytes
def test_sniff_mime_reads_the_magic_number():
    assert sniff_mime(make_image(fmt="JPEG")) == "image/jpeg"
    assert sniff_mime(make_image(fmt="PNG")) == "image/png"
    assert sniff_mime(make_image(fmt="WEBP")) == "image/webp"
    assert sniff_mime(pdf_bytes()) == "application/pdf"
    assert sniff_mime(b"GIF89a....") is None and sniff_mime(b"") is None and sniff_mime(b"<html>") is None
    assert [preview_kind(m) for m in ("image/jpeg", "image/webp", "application/pdf", "application/zip", None)] == [
        "image", "image", "pdf", "download", "download"]


@pytest.mark.parametrize("label,send", [
    ("jpg as photo", lambda env: env.identity_image(mime="image/jpeg", data=make_image((1600, 1200)))),
    ("jpg as document", lambda env: env.document(mime="image/jpeg", data=make_image((1600, 1200)))),
    ("JPG upper case, generic type", lambda env: env.document(mime="application/octet-stream",
                                                               data=make_image((1600, 1200)))),
    ("png", lambda env: env.document(mime="image/png", data=make_image((1012, 638), "PNG"))),
    ("pdf", lambda env: env.document(mime="application/pdf", data=pdf_bytes())),
])
async def test_certificate_upload_stores_the_real_type(env, label, send):
    await to_certificate(env)
    await send(env)
    assert await env.step() == "COLLECT_ID_DOCUMENT", label
    f = await env.farmer()
    (cert,) = await env.all(Media, Media.owner_id == f.id)
    expected = {"png": "image/png", "pdf": "application/pdf"}.get(label, "image/jpeg")
    assert cert.mime_type == expected and cert.storage_key.endswith({"image/jpeg": ".jpg", "image/png": ".png",
                                                                       "application/pdf": ".pdf"}[expected])
    assert sniff_mime(await env.c.storage.get(cert.storage_key)) == expected  # the stored bytes match


async def test_a_non_image_non_pdf_certificate_is_refused(env):
    await to_certificate(env)
    await env.document(mime="application/zip", data=b"PK\x03\x04 zipped")
    assert await env.step() == "ORG_CERTIFICATE" and "photo or a PDF" in env.graph.texts()[-1]


async def test_id_and_selfie_are_stored_with_their_real_type(env):
    await env.register_until("selfie")
    rows = await env.all(IdentityDocument)
    assert sorted(x.kind for x in rows) == ["ID_FRONT", "SELFIE"]
    for doc in rows:
        assert doc.mime_type == "image/jpeg" and sniff_mime(await env.c.identity.storage.get(doc.storage_key)) == doc.mime_type


async def test_crop_photos_are_stored_with_their_real_type(env):
    await env.approved_farmer()
    crop = await env.register_crop()
    photos = await env.all(Media, Media.owner_id == crop.id)
    assert len(photos) == 2 and all(p.mime_type.startswith("image/") for p in photos)
