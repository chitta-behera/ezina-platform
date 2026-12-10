"""Ops review API (moved from ezina-connect): permissions, farmer and crop queues, details, review decisions and their
rules, concurrency, audit, the notification outbox, signed file links, handoff release."""
from __future__ import annotations

import asyncio
import io
import logging
import time
import uuid
from datetime import UTC, date, datetime, timedelta

import pytest
from PIL import Image
from sqlalchemy import select

from ezina_domain.models import (
    ConversationSession,
    Crop,
    CropRegistration,
    CropRegistrationHistory,
    CropVariety,
    Farmer,
    FarmerOrganization,
    IdentityDocument,
    Media,
    ReviewActionLog,
    ReviewNotification,
)


def jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (40, 30), (30, 140, 60)).save(buf, format="JPEG")
    return buf.getvalue()


PDF = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF"
T0 = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)


# ------------------------------------------------------------------ seed data (what ezina-connect's flows write)
async def catalog(env):
    async with env.c.db.sessionmaker() as s, s.begin():
        if await s.get(Crop, "maize") is None:
            s.add(Crop(id="maize", names_by_locale={"en": "Maize"}, aliases=[], active=True, sort_order=1))
            s.add(Crop(id="beans", names_by_locale={"en": "Beans"}, aliases=[], active=True, sort_order=2))
            await s.flush()
            s.add(CropVariety(id="maize-h614", crop_id="maize", name="H614", aliases=[], variety_type="hybrid",
                              names_by_locale={}, active=True, sort_order=1))


async def farmer(env, *, status="pending_review", name="Wanjiru Kamau", wa_id="+254712345678",
                 farmer_type="individual", country="KE", name_match="MATCHED", face_match="MATCHED",
                 submitted_at=T0, org=False, handoff=False) -> uuid.UUID:
    async with env.c.db.sessionmaker() as s, s.begin():
        f = Farmer(wa_id=wa_id, full_name=name, farmer_type=farmer_type, country=country, language="en",
                   address_text="Kiamba Village, Njoro, Nakuru", consent_given=True, consent_text_version="v1",
                   consent_at=submitted_at, status=status, submitted_at=submitted_at,
                   name_match_status=name_match, name_match_score=97.5 if name_match == "MATCHED" else 70,
                   id_extracted_name=name.upper(), face_match_status=face_match,
                   face_match_score=95.1 if face_match == "MATCHED" else 60)
        s.add(f)
        await s.flush()
        if org:
            s.add(FarmerOrganization(farmer_id=f.id, org_name="Njoro Growers", legal_structure="cooperative",
                                     registration_number="CS/123", member_count=40, applicant_role="Chair"))
        if handoff:
            s.add(ConversationSession(phone=wa_id, farmer_id=f.id, answers={}, handoff=True, handoff_reason="help"))
        return f.id


async def crop(env, farmer_id, *, status="pending_review", crop_id="maize", harvest=date(2027, 3, 1),
               area=2.0, version=1) -> uuid.UUID:
    async with env.c.db.sessionmaker() as s, s.begin():
        c = CropRegistration(farmer_id=farmer_id, crop_id=crop_id, latitude=-0.37, longitude=35.94, area_value=area,
                             area_unit="acre", area_hectares=area * 0.4047, variety_type="hybrid",
                             variety_id="maize-h614" if crop_id == "maize" else None,
                             planting_month=date(2026, 10, 1), expected_harvest_month=harvest,
                             expected_qty_value=20, expected_qty_unit="bag", kg_per_bag=90, expected_qty_kg=1800,
                             sale_qty_value=10, sale_qty_kg=900, status=status, submitted_at=T0, version=version)
        s.add(c)
        await s.flush()
        s.add(CropRegistrationHistory(crop_registration_id=c.id, version=version, changed_by="farmer",
                                      change_type="submit", data_json=snapshot_of(c, [])))
        return c.id


def snapshot_of(c: CropRegistration, photos: list[str]) -> dict:
    from app.ops_views import snapshot
    return snapshot(c, photos)


async def media_file(env, owner_type: str, owner_id, data: bytes, purpose="crop_photo") -> uuid.UUID:
    key = f"test/{uuid.uuid4()}.bin"
    await env.c.media.put(key, data, "application/octet-stream")
    async with env.c.db.sessionmaker() as s, s.begin():
        m = Media(storage_key=key, mime_type="application/octet-stream", size=len(data), owner_type=owner_type,
                  owner_id=owner_id, purpose=purpose, sha256=uuid.uuid4().hex)
        s.add(m)
        await s.flush()
        return m.id


async def identity_file(env, farmer_id, kind="SELFIE") -> uuid.UUID:
    key = f"test/{uuid.uuid4()}.jpg"
    data = jpeg()
    await env.c.identity.put(key, data, "image/jpeg")
    async with env.c.db.sessionmaker() as s, s.begin():
        d = IdentityDocument(farmer_id=farmer_id, kind=kind, storage_key=key, mime_type="image/jpeg",
                             size_bytes=len(data), sha256=uuid.uuid4().hex)
        s.add(d)
        await s.flush()
        return d.id


async def rows(env, model, **where):
    async with env.c.db.sessionmaker() as s:
        q = select(model)
        for k, v in where.items():
            q = q.where(getattr(model, k) == v)
        return list((await s.execute(q)).scalars())


async def review(env, kind, id_, action, **body):
    return await env.client.post(f"/api/admin/{kind}/{id_}/review", json={"action": action, **body})


# ------------------------------------------------------------------ permissions
async def test_ops_api_needs_a_signed_in_admin_or_operation_user(env):
    fid = await farmer(env)
    paths = ["/api/admin/farmers", f"/api/admin/farmers/{fid}", "/api/admin/farmers/counts", "/api/admin/crops",
             "/api/admin/crops/counts", "/api/admin/review-fields", f"/api/admin/farmers/{fid}/review-actions"]
    for p in paths:
        assert (await env.client.get(p)).status_code == 401, p
    assert (await review(env, "farmers", fid, "approve")).status_code == 401
    await env.verified_buyer()  # wrong role
    for p in paths:
        assert (await env.client.get(p)).status_code == 403, p
    assert (await review(env, "farmers", fid, "approve")).status_code == 403
    for role in ("operation", "admin"):
        await env.staff(role)
        for p in paths:
            assert (await env.client.get(p)).status_code == 200, (role, p)
    r = await env.client.post(f"/api/admin/farmers/{fid}/review", json={"action": "approve"},
                              headers={"Origin": "https://evil.example"})
    assert r.status_code == 403  # cross-site
    assert (await rows(env, Farmer))[0].status == "pending_review"


# ------------------------------------------------------------------ farmer queue
async def test_farmer_queue_filters_search_counts_and_pagination(env):
    await env.staff()
    a = await farmer(env, name="Wanjiru Kamau", wa_id="+254712345678", submitted_at=T0)
    b = await farmer(env, name="Otieno Ouma", wa_id="+254733000111", name_match="MISMATCH",
                     submitted_at=T0 + timedelta(days=3), farmer_type="cooperative", org=True)
    c = await farmer(env, name="Achieng Ondiek", wa_id="+256700000222", country="UG", face_match="PARTIAL",
                     status="approved", submitted_at=T0 + timedelta(days=6))
    await farmer(env, name="Kip", wa_id="+254700000333", status="rejected")
    ids = lambda r: [i["id"] for i in r.json()["items"]]  # noqa: E731
    get = lambda **p: env.client.get("/api/admin/farmers", params=p)  # noqa: E731

    counts = (await env.client.get("/api/admin/farmers/counts")).json()
    assert counts["pending_review"] == 2 and counts["approved"] == 1 and counts["rejected"] == 1
    assert counts["needs_info"] == 0 and counts["all"] == 4
    r = await get(status="pending_review")
    assert r.json()["total"] == 2 and ids(r) == [str(b), str(a)]  # newest submission first
    assert ids(await get(status="pending_review", order="asc")) == [str(a), str(b)]
    assert set(ids(await get(flagged="true"))) == {str(b), str(c)}
    assert ids(await get(name_match="mismatch")) == [str(b)]
    assert ids(await get(face_match="partial")) == [str(c)]
    assert ids(await get(farmer_type="cooperative")) == [str(b)]
    assert ids(await get(country="UG")) == [str(c)]
    assert ids(await get(q="otieno")) == [str(b)]
    assert ids(await get(q="0733 000")) == [str(b)]  # phone digits
    assert set(ids(await get(submitted_from="2026-12-02", submitted_to="2026-12-07"))) == {str(b), str(c)}
    page = await get(limit=2, offset=2, sort="full_name", order="asc")
    assert page.json()["total"] == 4 and len(page.json()["items"]) == 2
    row = (await get(q="wanjiru")).json()["items"][0]
    assert row["phone_masked"] == "+25*******678" and row["wa_id"] == "+254712345678"  # existing field kept
    assert row["verification_flagged"] is False and row["name_match_score"] == 97.5


async def test_farmer_detail_keeps_every_existing_field_and_adds_file_links(env):
    await env.staff()
    fid = await farmer(env, farmer_type="cooperative", org=True, handoff=True)
    cert = await media_file(env, "farmer", fid, PDF, purpose="org_certificate")
    selfie = await identity_file(env, fid)
    d = (await env.client.get(f"/api/admin/farmers/{fid}")).json()
    old_keys = {"id", "wa_id", "full_name", "farmer_type", "status", "country", "language", "address_text",
                "address_lat", "address_lng", "id_document_status", "selfie_status", "name_match_status",
                "face_match_status", "opted_out", "submitted_at", "created_at", "profile_name", "farmer_type_other",
                "consent_given", "consent_text_version", "consent_at", "review_note", "review_requested_fields",
                "reviewed_by", "reviewed_at", "verification", "organization", "files", "identity_documents", "crops",
                "review_history", "session", "recent_messages"}
    assert old_keys <= set(d)
    assert d["verification"]["id_extracted_name"] == "WANJIRU KAMAU" and d["verification"]["name_match_score"] == 97.5
    assert d["organization"]["org_name"] == "Njoro Growers" and d["session"]["handoff"] is True
    assert d["files"][0]["id"] == str(cert) and d["files"][0]["file"]["url"].startswith(f"/api/admin/files/media/{cert}?")
    assert d["identity_documents"][0]["id"] == str(selfie)
    assert d["can_review"] is True and "organization" in d["review_fields"]


# ------------------------------------------------------------------ farmer review
async def test_approving_a_farmer_records_the_user_and_queues_the_notification(env):
    me = await env.staff()
    fid = await farmer(env)
    loaded = (await env.client.get(f"/api/admin/farmers/{fid}")).json()["updated_at"]
    r = await review(env, "farmers", fid, "approve", expected_updated_at=loaded)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["farmer_id"] == str(fid) and body["status"] == "approved" and body["notification"] == "queued"
    (f,) = await rows(env, Farmer)
    assert f.status == "approved" and f.reviewed_by == me["id"] and f.reviewed_at is not None
    (act,) = await rows(env, ReviewActionLog)
    assert (act.entity_type, act.action, act.ops_user_id) == ("farmer", "approve", me["id"])
    (n,) = await rows(env, ReviewNotification)
    assert (n.status, n.entity_id, n.action, n.review_action_id, n.attempts) == ("pending", fid, "approve", act.id, 0)
    hist = (await env.client.get(f"/api/admin/farmers/{fid}/review-actions")).json()["items"]
    assert hist[0]["ops_user_name"] == "Operation User" and hist[0]["notification"]["status"] == "pending"


@pytest.mark.parametrize("action,body,field", [
    ("reject", {}, "note"),
    ("reject", {"note": "   "}, "note"),
    ("request_info", {"fields": ["name"]}, "note"),
    ("request_info", {"note": "Please resend"}, "fields"),
    ("request_info", {"note": "x", "fields": ["shoe_size"]}, "fields"),
    ("request_info", {"note": "x", "fields": ["organization"]}, "fields"),  # an individual has none
])
async def test_reject_and_request_info_need_a_reason_or_note_and_valid_fields(env, action, body, field):
    await env.staff()
    fid = await farmer(env)
    r = await review(env, "farmers", fid, action, **body)
    assert r.status_code == 422 and r.json()["detail"]["field"] == field
    assert await rows(env, ReviewActionLog) == [] and await rows(env, ReviewNotification) == []
    assert (await rows(env, Farmer))[0].status == "pending_review"


async def test_reject_and_request_info_store_the_note_and_fields(env):
    await env.staff()
    a, b = await farmer(env), await farmer(env, wa_id="+254700000999")
    r = await review(env, "farmers", a, "reject", note="Not a farmer")
    assert r.json()["status"] == "rejected"
    r = await review(env, "farmers", b, "request_info", note="The ID photo is blurry", fields=["id_document", "name"])
    assert r.json()["status"] == "needs_info"
    f = (await rows(env, Farmer, id=b))[0]
    assert f.review_note == "The ID photo is blurry" and f.review_requested_fields == ["id_document", "name"]
    notes = {n.action: (n.note, n.requested_fields) for n in await rows(env, ReviewNotification)}
    assert notes == {"reject": ("Not a farmer", None),
                     "request_info": ("The ID photo is blurry", ["id_document", "name"])}


async def test_only_pending_farmers_can_be_reviewed(env):
    await env.staff()
    for status in ("in_progress", "approved", "rejected", "needs_info"):
        fid = await farmer(env, status=status, wa_id=f"+2547{abs(hash(status)) % 10**8:08d}")
        r = await review(env, "farmers", fid, "approve")
        assert r.status_code == 409 and r.json()["detail"]["code"] == "invalid_status", status
    assert await rows(env, ReviewActionLog) == []
    assert (await review(env, "farmers", uuid.uuid4(), "approve")).status_code == 404


async def test_two_reviewers_at_once_only_one_succeeds(env):
    await env.staff()
    fid = await farmer(env)
    other = dict(env.client.cookies)
    await env.staff()
    mine = dict(env.client.cookies)

    async def act(cookies, action, **body):
        return await env.client.post(f"/api/admin/farmers/{fid}/review", json={"action": action, **body},
                                     cookies=cookies)

    env.client.cookies.clear()
    results = await asyncio.gather(act(mine, "approve"), act(other, "reject", note="duplicate"))
    codes = sorted(r.status_code for r in results)
    assert codes == [200, 409]
    loser = next(r for r in results if r.status_code == 409)
    assert loser.json()["detail"]["message"].startswith(("This record was just updated", "farmer is"))
    assert len(await rows(env, ReviewActionLog)) == 1 and len(await rows(env, ReviewNotification)) == 1


async def test_a_record_changed_since_it_was_loaded_gives_a_conflict(env):
    await env.staff()
    fid = await farmer(env)
    loaded = (await env.client.get(f"/api/admin/farmers/{fid}")).json()["updated_at"]
    async with env.c.db.sessionmaker() as s, s.begin():  # the farmer edits something on WhatsApp meanwhile
        f = await s.get(Farmer, fid)
        f.address_text, f.updated_at = "Elsewhere, Nakuru", datetime.now(UTC) + timedelta(seconds=1)
    r = await review(env, "farmers", fid, "approve", expected_updated_at=loaded)
    assert r.status_code == 409 and r.json()["detail"] == {
        "code": "conflict", "message": "This record was just updated by someone else. Reload to see the latest.",
        "field": None}
    # the same click again after the record was decided is also a conflict, not a second decision
    fresh = (await env.client.get(f"/api/admin/farmers/{fid}")).json()["updated_at"]
    assert (await review(env, "farmers", fid, "approve", expected_updated_at=fresh)).status_code == 200
    again = await review(env, "farmers", fid, "approve", expected_updated_at=fresh)
    assert again.status_code == 409 and again.json()["detail"]["code"] == "conflict"
    assert len(await rows(env, ReviewNotification)) == 1


# ------------------------------------------------------------------ crops
async def test_a_crop_can_be_approved_only_when_its_farmer_is_approved(env):
    await env.staff()
    await catalog(env)
    fid = await farmer(env)  # pending
    cid = await crop(env, fid)
    row = (await env.client.get("/api/admin/crops")).json()["items"][0]
    assert row["can_approve"] is False and "Approve the farmer first" in row["approve_blocked_reason"]
    assert row["farmer"]["status"] == "pending_review" and row["crop_name"] == "Maize" and row["variety_name"] == "H614"
    r = await review(env, "crops", cid, "approve")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "farmer_not_approved"
    assert await rows(env, ReviewActionLog) == []
    # rejecting or asking for information is allowed whatever the farmer's status
    assert (await review(env, "crops", cid, "request_info", note="Closer photo", fields=["photos"])).status_code == 200
    assert (await review(env, "farmers", fid, "approve")).status_code == 200
    cid2 = await crop(env, fid, crop_id="beans")
    d = (await env.client.get(f"/api/admin/crops/{cid2}")).json()
    assert d["can_approve"] is True and d["farmer"]["status"] == "approved"
    r = await review(env, "crops", cid2, "approve", expected_updated_at=d["updated_at"])
    assert r.status_code == 200 and r.json()["status"] == "approved" and r.json()["notification"] == "queued"


async def test_crop_review_rules(env):
    await env.staff()
    await catalog(env)
    fid = await farmer(env, status="approved")
    cid = await crop(env, fid)
    assert (await review(env, "crops", cid, "reject")).json()["detail"]["field"] == "note"
    r = await review(env, "crops", cid, "request_info", note="x", fields=["address"])  # a farmer group, not a crop one
    assert r.status_code == 422 and r.json()["detail"]["field"] == "fields"
    async with env.c.db.sessionmaker() as s, s.begin():
        (await s.get(CropRegistration, cid)).deleted_at = datetime.now(UTC)
    assert (await review(env, "crops", cid, "approve")).status_code == 409
    done = await crop(env, fid, status="approved")
    assert (await review(env, "crops", done, "approve")).json()["detail"]["code"] == "invalid_status"


async def test_crop_queue_filters_and_counts(env):
    await env.staff()
    await catalog(env)
    a = await farmer(env, status="approved", name="Wanjiru")
    b = await farmer(env, status="pending_review", name="Otieno", wa_id="+256700000444", country="UG")
    c1 = await crop(env, a, harvest=date(2027, 2, 1))
    c2 = await crop(env, a, crop_id="beans", status="approved", harvest=date(2027, 5, 1))
    c3 = await crop(env, b, harvest=date(2027, 8, 1))
    ids = lambda r: {i["id"] for i in r.json()["items"]}  # noqa: E731
    get = lambda **p: env.client.get("/api/admin/crops", params=p)  # noqa: E731
    counts = (await env.client.get("/api/admin/crops/counts")).json()
    assert counts["pending_review"] == 2 and counts["approved"] == 1 and counts["all"] == 3
    assert ids(await get(status="pending_review")) == {str(c1), str(c3)}
    assert ids(await get(crop="beans")) == {str(c2)}
    assert ids(await get(variety_type="hybrid")) == {str(c1), str(c2), str(c3)}
    assert ids(await get(country="UG")) == {str(c3)}
    assert ids(await get(harvest_from="2027-03", harvest_to="2027-06")) == {str(c2)}
    assert ids(await get(farmer_status="pending_review")) == {str(c3)}
    assert ids(await get(q="otieno")) == {str(c3)}
    assert ids(await get(visible_to_buyers="true")) == {str(c2)}  # the shared buyer-visibility rule
    assert (await get(harvest_from="March")).status_code == 422
    catalog_ = (await env.client.get("/api/admin/crop-catalog")).json()
    assert [c["id"] for c in catalog_["crops"]] == ["maize", "beans"] and catalog_["varieties"][0]["name"] == "H614"


async def test_crop_detail_shows_what_changed_since_the_last_approval(env):
    await env.staff()
    await catalog(env)
    fid = await farmer(env, status="approved")
    cid = await crop(env, fid, area=2.0)
    assert (await review(env, "crops", cid, "approve")).status_code == 200
    first = (await env.client.get(f"/api/admin/crops/{cid}")).json()
    assert first["changes_since_approval"]["last_approved_version"] == 1
    assert first["changes_since_approval"]["changes"] == []
    async with env.c.db.sessionmaker() as s, s.begin():  # the farmer edits the approved crop on WhatsApp
        c = await s.get(CropRegistration, cid)
        c.area_value, c.area_hectares, c.expected_harvest_month = 3.5, 1.41, date(2027, 4, 1)
        c.status, c.version = "pending_review", 2
        await s.flush()
        s.add(CropRegistrationHistory(crop_registration_id=c.id, version=2, changed_by="farmer", change_type="edit",
                                      data_json=snapshot_of(c, [])))
    d = (await env.client.get(f"/api/admin/crops/{cid}")).json()
    ch = d["changes_since_approval"]
    assert ch["last_approved_version"] == 1 and d["version"] == 2
    assert {(x["field"], x["before"], x["after"]) for x in ch["changes"]} == {
        ("area_value", 2.0, 3.5), ("expected_harvest_month", "2027-03", "2027-04")}
    assert [h["version"] for h in d["history"]] == [1, 2] and d["review_history"][0]["action"] == "approve"
    assert d["farmer"]["phone_masked"] == "+25*******678" and d["latitude"] == -0.37


# ------------------------------------------------------------------ files
async def test_file_links_are_signed_short_lived_and_need_a_staff_session(env, caplog):
    await env.staff()
    await catalog(env)
    fid = await farmer(env, status="approved")
    cid = await crop(env, fid)
    await media_file(env, "crop", cid, jpeg())
    await media_file(env, "crop", cid, PDF)
    await media_file(env, "crop", cid, b"just some text")
    await identity_file(env, fid)
    photos = (await env.client.get(f"/api/admin/crops/{cid}")).json()["photos"]
    img, pdf, other = (p["file"]["url"] for p in photos)
    r = await env.client.get(img)
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"  # stored as octet-stream: sniffed
    assert r.headers["content-disposition"].startswith("inline;") and r.headers["cache-control"] == "private, no-store"
    r = await env.client.get(pdf)
    assert r.headers["content-type"] == "application/pdf" and r.headers["content-disposition"].startswith("inline;")
    r = await env.client.get(other)
    assert r.headers["content-type"] == "application/octet-stream" and r.headers["content-disposition"].startswith("attachment;")
    assert (await env.client.get(img.replace("sig=", "sig=0"))).status_code == 403
    assert (await env.client.get(img.split("?")[0])).status_code == 403
    expired = img.split("?")[0] + f"?exp={int(time.time()) - 5}&sig=x"
    assert (await env.client.get(expired)).status_code == 403
    caplog.set_level(logging.INFO, logger="ezina.core.files")
    ident = (await env.client.get(f"/api/admin/farmers/{fid}")).json()["identity_documents"][0]["file"]["url"]
    assert (await env.client.get(ident)).status_code == 200
    assert any(r.getMessage() == "identity file viewed" for r in caplog.records)
    env.client.cookies.clear()
    assert (await env.client.get(img)).status_code == 401  # a leaked link alone is not enough


# ------------------------------------------------------------------ handoff, fields, happy path
async def test_release_handoff(env):
    await env.staff()
    fid = await farmer(env, handoff=True)
    r = await env.client.post(f"/api/admin/farmers/{fid}/handoff/release")
    assert r.status_code == 200 and r.json() == {"farmer_id": str(fid), "handoff": False}
    assert (await env.client.post(f"/api/admin/farmers/{fid}/handoff/release")).status_code == 409


async def test_review_fields_come_from_the_shared_definition(env):
    await env.staff()
    from ezina_domain.review_fields import CROP_FIELD_LABELS, FARMER_FIELD_LABELS
    assert (await env.client.get("/api/admin/review-fields")).json() == {"farmer": FARMER_FIELD_LABELS,
                                                                         "crop": CROP_FIELD_LABELS}


async def test_happy_path_approve_farmer_then_crop(env):
    await env.staff("admin")
    await catalog(env)
    fid = await farmer(env)
    cid = await crop(env, fid)
    queue = (await env.client.get("/api/admin/farmers", params={"status": "pending_review"})).json()["items"]
    assert [f["id"] for f in queue] == [str(fid)]
    d = (await env.client.get(f"/api/admin/farmers/{fid}")).json()
    assert (await review(env, "farmers", fid, "approve", expected_updated_at=d["updated_at"])).status_code == 200
    crops = (await env.client.get("/api/admin/crops", params={"status": "pending_review"})).json()["items"]
    assert crops[0]["id"] == str(cid) and crops[0]["can_approve"] is True
    cd = (await env.client.get(f"/api/admin/crops/{cid}")).json()
    assert (await review(env, "crops", cid, "approve", expected_updated_at=cd["updated_at"])).status_code == 200
    assert {(n.entity_type, n.action, n.status) for n in await rows(env, ReviewNotification)} == {
        ("farmer", "approve", "pending"), ("crop", "approve", "pending")}
    visible = (await env.client.get("/api/admin/crops", params={"visible_to_buyers": "true"})).json()["items"]
    assert [c["id"] for c in visible] == [str(cid)]


async def test_responses_never_carry_identity_storage_keys_or_the_id_name_in_the_queue(env):
    await env.staff()
    fid = await farmer(env)
    await identity_file(env, fid)
    detail = await env.client.get(f"/api/admin/farmers/{fid}")
    (doc,) = await rows(env, IdentityDocument)
    assert doc.storage_key not in detail.text  # identity images: a signed link only
    assert "storage_key" not in detail.json()["identity_documents"][0]
    listing = await env.client.get("/api/admin/farmers")
    assert "WANJIRU KAMAU" not in listing.text  # the name read from the ID appears only in the detail


async def test_missing_files_and_links_for_another_kind(env):
    await env.staff()
    fid = await farmer(env)
    await identity_file(env, fid)
    url = (await env.client.get(f"/api/admin/farmers/{fid}")).json()["identity_documents"][0]["file"]["url"]
    other_kind = url.replace("/identity/", "/media/")  # a signature is for one kind and one file
    assert (await env.client.get(other_kind)).status_code == 403
    from app.ops_views import file_link
    missing = file_link(env.c.settings, "media", uuid.uuid4(), "image/jpeg")["url"]
    assert (await env.client.get(missing)).status_code == 404
    assert (await env.client.get(f"/api/admin/files/other/{uuid.uuid4()}?exp=1&sig=x")).status_code == 422
