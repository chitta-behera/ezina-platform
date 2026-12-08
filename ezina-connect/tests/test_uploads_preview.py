"""Uploads (certificate, ID, selfie, crop photos): the type is read from the bytes, and the Ops review shows every
image as a preview, a PDF in an embedded viewer and anything else as a download (signed links, inline)."""
from __future__ import annotations

import io

import pytest
from PIL import Image

from app.models import IdentityDocument, Media
from app.services.file_types import preview_kind, sniff_mime
from app.workflows import messages as M
from tests.conftest import ADMIN_KEY, make_image

H = {"X-API-Key": ADMIN_KEY}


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
async def test_certificate_upload_stores_the_real_type_and_previews_in_the_ops_review(env, label, send):
    await to_certificate(env)
    await send(env)
    assert await env.step() == "COLLECT_ID_DOCUMENT", label
    f = await env.farmer()
    (cert,) = await env.all(Media, Media.owner_id == f.id)
    expected = {"png": "image/png", "pdf": "application/pdf"}.get(label, "image/jpeg")
    assert cert.mime_type == expected and cert.storage_key.endswith({"image/jpeg": ".jpg", "image/png": ".png",
                                                                       "application/pdf": ".pdf"}[expected])
    d = (await env.client.get(f"/api/admin/farmers/{f.id}", headers=H)).json()
    (file,) = d["files"]
    assert file["file"]["preview"] == ("pdf" if expected == "application/pdf" else "image")
    r = await env.client.get(file["file"]["url"])  # the signed link works without the header (an <img>/<iframe>)
    assert r.status_code == 200 and r.headers["content-type"] == expected
    assert r.headers["content-disposition"].startswith("inline;") and r.headers["x-content-type-options"] == "nosniff"
    assert r.content == await env.c.storage.get(cert.storage_key)


async def test_a_non_image_non_pdf_certificate_is_refused(env):
    await to_certificate(env)
    await env.document(mime="application/zip", data=b"PK\x03\x04 zipped")
    assert await env.step() == "ORG_CERTIFICATE" and "photo or a PDF" in env.graph.texts()[-1]


async def test_id_and_selfie_previews_use_signed_links_and_are_never_cached_publicly(env):
    await env.register_until("selfie")
    f = await env.farmer()
    d = (await env.client.get(f"/api/admin/farmers/{f.id}", headers=H)).json()
    assert sorted(x["kind"] for x in d["identity_documents"]) == ["ID_FRONT", "SELFIE"]
    for doc in d["identity_documents"]:
        assert doc["file"]["preview"] == "image"
        r = await env.client.get(doc["file"]["url"])
        assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
        assert r.headers["content-disposition"].startswith("inline;") and "private" in r.headers["cache-control"]


async def test_crop_photo_previews(env):
    await env.approved_farmer()
    crop = await env.register_crop()
    d = (await env.client.get(f"/api/admin/crops/{crop.id}", headers=H)).json()
    assert len(d["photos"]) == 2 and all(p["file"]["preview"] == "image" for p in d["photos"])
    r = await env.client.get(d["photos"][0]["file"]["url"])
    assert r.status_code == 200 and r.headers["content-type"].startswith("image/")


async def test_file_links_need_a_valid_signature_or_the_api_key(env):
    await env.register_until("id")
    f = await env.farmer()
    d = (await env.client.get(f"/api/admin/farmers/{f.id}", headers=H)).json()
    url = d["identity_documents"][0]["file"]["url"]
    path = url.split("?")[0]
    assert (await env.client.get(path)).status_code == 401  # no signature, no key
    assert (await env.client.get(path, headers=H)).status_code == 200  # the API key works too
    tampered = url.replace("sig=", "sig=0")
    assert (await env.client.get(tampered)).status_code == 403
    expired = url.split("exp=")[0] + "exp=1&" + "sig=" + url.split("sig=")[1]
    assert (await env.client.get(expired)).status_code == 403
    other = url.replace(path, path.replace("/identity/", "/media/"))  # a signature is for one kind and one file
    assert (await env.client.get(other)).status_code == 403


async def test_a_stored_file_of_unknown_type_is_served_as_a_download(env):
    await to_certificate(env)
    await env.document(mime="image/jpeg", data=make_image((800, 600)))
    f = await env.farmer()
    (cert,) = await env.all(Media, Media.owner_id == f.id)
    await env.c.storage.put(cert.storage_key, b"<html><script>alert(1)</script></html>", "text/html")
    async with env.c.db.sessionmaker() as s, s.begin():
        (await s.get(Media, cert.id)).mime_type = "application/octet-stream"  # e.g. an old row
    r = await env.client.get(f"/api/admin/files/media/{cert.id}", headers=H)
    assert r.headers["content-type"] == "application/octet-stream"
    assert r.headers["content-disposition"].startswith("attachment;")


async def test_an_old_row_with_a_generic_type_is_served_with_the_type_of_its_bytes(env):
    await to_certificate(env)
    await env.document(mime="image/jpeg", data=make_image((800, 600)))
    f = await env.farmer()
    (cert,) = await env.all(Media, Media.owner_id == f.id)
    async with env.c.db.sessionmaker() as s, s.begin():
        (await s.get(Media, cert.id)).mime_type = "application/octet-stream"
    r = await env.client.get(f"/api/admin/files/media/{cert.id}", headers=H)
    assert r.headers["content-type"] == "image/jpeg" and r.headers["content-disposition"].startswith("inline;")


async def test_missing_files_are_404(env):
    import uuid
    assert (await env.client.get(f"/api/admin/files/media/{uuid.uuid4()}", headers=H)).status_code == 404
    assert (await env.client.get(f"/api/admin/files/identity/{uuid.uuid4()}", headers=H)).status_code == 404
    assert (await env.client.get(f"/api/admin/files/other/{uuid.uuid4()}", headers=H)).status_code == 422


async def test_identity_rows_never_expose_the_storage_key(env):
    await env.register_until("id")
    f = await env.farmer()
    body = (await env.client.get(f"/api/admin/farmers/{f.id}", headers=H)).text
    keys = [d.storage_key for d in await env.all(IdentityDocument)]
    assert keys and not any(k in body for k in keys)


# ------------------------------------------------------------------ the Ops page
async def test_ops_page_is_served_with_a_strict_content_security_policy(env):
    r = await env.client.get("/ops")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    assert "script-src 'self'" in r.headers["content-security-policy"] and "Ezina Ops review" in r.text
    js = await env.client.get("/ops/app.js")
    assert js.status_code == 200 and "javascript" in js.headers["content-type"]
    assert "innerHTML" not in js.text  # values from the API are only ever set as text
    assert (await env.client.get("/ops/../app/config.py")).status_code == 404
    assert (await env.client.get("/ops/secrets.txt")).status_code == 404
