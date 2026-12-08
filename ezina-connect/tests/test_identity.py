"""Identity verification in Farmer Registration (Kenya): the National ID (photo or PDF) and a selfie, both optional.

The ID document handling is reused from the earlier flow; only the steps around it changed.
"""
from __future__ import annotations

import io
import logging
import os
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

import pytest
from PIL import Image
from sqlalchemy import select

from app.database import utcnow
from app.enums import Intent
from app.models import ConversationSession, Farmer, IdentityDocument, Media, Message
from app.services.claude_service import build_user_message
from app.services.identity_service import IdentityRejected
from app.workflows import messages as M
from tests.conftest import ADMIN_KEY, make_ai, make_image

ADMIN = {"X-API-Key": ADMIN_KEY}


# ------------------------------------------------------------------ helpers
async def to_id_step(env):
    """Registration up to the ID step (an individual farmer in Kenya: the National ID is the only type)."""
    await env.register_until("address")
    assert await env.step() == "COLLECT_ID_DOCUMENT"


async def draft(env) -> dict:
    return await env.answers()


async def identity_rows(env, *where):
    return await env.all(IdentityDocument, *where)


async def age_challenge(env, minutes: int):
    async with env.c.db.sessionmaker() as s, s.begin():
        sess = (await s.execute(select(ConversationSession))).scalars().one()
        d = dict(sess.answers)
        d["selfie_challenge_at"] = (utcnow() - timedelta(minutes=minutes)).isoformat()
        sess.answers = d


def pdf_of_image(size=(1200, 800)) -> bytes:
    buf = io.BytesIO()
    Image.open(io.BytesIO(make_image(size))).save(buf, format="PDF", resolution=72)
    return buf.getvalue()


# ------------------------------------------------------------------ the Kenyan National ID
async def test_kenya_needs_no_id_type_choice_and_asks_for_the_front_only(env):
    await to_id_step(env)
    body = env.graph.texts()[-1]
    assert "Kenyan National ID card" in body and "*front*" in body and "PDF" in body
    assert env.graph.last_buttons() == [M.BTN_SKIP]  # optional: Skip only, no Back / Cancel
    assert (await draft(env))["id_type"] == "KENYA_ID"


async def test_id_photo_accepted_and_stored_privately(env, settings):
    await to_id_step(env)
    await env.identity_image()
    (row,) = await identity_rows(env)
    assert (row.kind, row.id_document_type, row.status, row.country) == ("ID_FRONT", "KENYA_ID", "ACCEPTED", "KE")
    assert row.mime_type == "image/jpeg" and len(row.sha256) == 64 and row.quality_result["width"] == 800
    # separate private storage, not the crop-photo storage, and not a media row
    identity_root = Path(env.c.identity.storage.root)
    assert (identity_root / row.storage_key).exists()
    assert identity_root != Path(settings.media_local_dir).resolve()
    assert not (Path(settings.media_local_dir) / row.storage_key).exists()
    assert await env.all(Media) == []
    assert await env.step() == "COLLECT_SELFIE"  # one photo is enough


async def test_low_resolution_rejected_with_one_tip_and_not_stored(env):
    await to_id_step(env)
    await env.identity_image(size=(300, 300))
    assert await identity_rows(env) == []
    assert M.ID_TOO_SMALL in env.graph.texts()[-1] and "send it as a Document" in env.graph.texts()[-1]
    assert (await draft(env))["id_attempts"] == 1 and await env.step() == "COLLECT_ID_DOCUMENT"
    await env.identity_image()  # a good one is accepted afterwards and resets the counter
    assert len(await identity_rows(env)) == 1 and (await draft(env))["id_attempts"] == 0


async def test_a_second_too_small_id_is_accepted_and_the_flow_continues(env):
    await to_id_step(env)
    await env.identity_image(size=(400, 250))
    assert M.ID_TOO_SMALL in env.graph.texts()[-1] and await identity_rows(env) == []
    await env.identity_image(size=(400, 250))  # second try: accepted (the ID is optional; Ops review it)
    (row,) = await identity_rows(env)
    assert row.status == "ACCEPTED" and row.quality_result["low_resolution"] is True
    assert (row.quality_result["width"], row.quality_result["height"]) == (400, 250)
    assert await env.step() == "COLLECT_SELFIE"


@pytest.mark.parametrize("size", [(1012, 638), (1600, 1200), (1200, 1600), (900, 500)])
async def test_normal_and_whatsapp_compressed_id_photos_pass_the_size_check(env, size):
    await to_id_step(env)
    await env.identity_image(size=size)  # 1012 x 638: the test ID card; ~1600 px long side: WhatsApp-compressed
    (row,) = await identity_rows(env)
    assert row.status == "ACCEPTED" and "low_resolution" not in row.quality_result
    assert await env.step() == "COLLECT_SELFIE"


@pytest.mark.parametrize("mime,fmt,as_document", [
    ("image/jpeg", "JPEG", False),  # a .jpg sent as a photo
    ("image/jpeg", "JPEG", True),  # a .jpg sent as a Document
    ("application/octet-stream", "JPEG", True),  # a .JPG (upper case) Document WhatsApp reports as a generic file
    ("image/png", "PNG", True),
    ("image/webp", "WEBP", False),
])
async def test_id_type_is_read_from_the_bytes_whatever_whatsapp_reports(env, mime, fmt, as_document):
    await to_id_step(env)
    data = make_image((1012, 638), fmt)
    if as_document:
        await env.document(mime=mime, data=data)
    else:
        await env.identity_image(mime=mime, data=data)
    (row,) = await identity_rows(env)
    assert row.status == "ACCEPTED" and row.mime_type == ("image/jpeg" if fmt == "JPEG" else "image/png")
    assert await env.step() == "COLLECT_SELFIE"


async def test_id_upload_logs_dimensions_bytes_and_type(env, caplog):
    await to_id_step(env)
    with caplog.at_level(logging.INFO, logger="ezina.identity"):
        await env.document(mime="application/octet-stream", data=make_image((1012, 638), "JPEG"))
    rec = next(r for r in caplog.records if r.getMessage() == "identity upload received")
    assert (rec.width, rec.height, rec.mime, rec.reported_mime, rec.message_type) == (
        1012, 638, "image/jpeg", "application/octet-stream", "document")
    assert rec.bytes > 0


async def test_wrong_mime_and_unreadable_files_rejected(env):
    await to_id_step(env)
    await env.identity_image(mime="image/gif", data=b"GIF89a....")
    assert await env.step() == "COLLECT_ID_DOCUMENT"
    await env.identity_image(data=b"\xff\xd8\xff\xe0" + b"x" * 200)  # claims JPEG but cannot be opened
    assert "couldn't open" in env.graph.texts()[-1]
    assert await identity_rows(env) == []
    assert (await draft(env))["id_attempts"] == 2


async def test_three_failures_set_needs_help_and_flow_continues(env):
    await to_id_step(env)
    for _ in range(3):
        await env.identity_image(data=b"not an image")
    d = await draft(env)
    assert d["id_needs_help"] is True and d["id_attempts"] == 0
    assert await env.step() == "COLLECT_SELFIE"  # moved on
    assert M.ID_NEEDS_HELP in env.graph.texts()[-1]


# ------------------------------------------------------------------ documents (the ID may be a PDF)
async def test_id_sent_as_pdf_is_stored_as_a_png_of_its_first_page(env):
    await to_id_step(env)
    await env.document(data=pdf_of_image())
    (row,) = await identity_rows(env)
    assert (row.kind, row.mime_type, row.status) == ("ID_FRONT", "image/png", "ACCEPTED")
    assert await env.step() == "COLLECT_SELFIE"


async def test_unreadable_pdf_is_refused(env):
    await to_id_step(env)
    await env.document()  # a PDF with no page
    assert await identity_rows(env) == []
    assert "PDF" in env.graph.texts()[-1] and await env.step() == "COLLECT_ID_DOCUMENT"


async def test_id_sent_as_image_document_is_accepted(env):
    await to_id_step(env)
    await env.document(mime="image/png")
    (row,) = await identity_rows(env)
    assert (row.kind, row.mime_type) == ("ID_FRONT", "image/png")
    (m,) = await env.all(Message, Message.type == "document", Message.content["mime_type"].as_string() == "image/png")
    assert "filename" not in m.content and "caption" not in m.content


async def test_documents_where_none_is_asked_are_refused(env):
    await env.register_until("consent")  # the name step
    await env.document()
    assert M.WRONG_TYPE in env.graph.texts()[-1]
    assert await identity_rows(env) == [] and await env.all(Media) == []
    assert any(m.type == "document" for m in await env.all(Message))  # still persisted


async def test_document_at_selfie_step_asks_for_a_live_photo(env):
    await env.register_until("id")
    await env.document()
    assert "front camera" in env.graph.texts()[-1] and await identity_rows(env, IdentityDocument.kind == "SELFIE") == []


# ------------------------------------------------------------------ typed ID numbers
async def test_typed_id_number_is_redacted_everywhere(env, caplog):
    caplog.set_level(logging.DEBUG)
    await to_id_step(env)
    await env.text("my id is 12345678")
    (m,) = await env.all(Message, Message.direction == "INBOUND", Message.content["text"].as_string().contains("my id"))
    assert "12345678" not in str(m.content) and "[ID number removed]" in m.content["text"]
    assert m.processing_status == "processed"
    assert "12345678" not in str(await draft(env))
    assert "12345678" not in caplog.text and "12345678" not in str(env.graph.sent)
    assert M.ID_NUMBER_REFUSED in env.graph.texts()[-1] and await env.step() == "COLLECT_ID_DOCUMENT"


async def test_caption_numbers_are_redacted(env):
    await to_id_step(env)
    p = env.fixture("image")
    env._msg(p)["image"].update(id=env.add_media(), caption="id 123456789012")
    await env.post(p)
    stored = " ".join(str(m.content) for m in await env.all(Message, Message.direction == "INBOUND"))
    assert "123456789012" not in stored


# ------------------------------------------------------------------ reused images
async def test_reused_image_is_rejected(env):
    await to_id_step(env)
    data = make_image()
    await env.identity_image(data=data)
    await env.identity_image(data=data)  # the same image again, as the selfie
    assert len(await identity_rows(env)) == 1
    assert "already been used" in env.graph.texts()[-1]


async def test_reuse_detection_spans_farmers(env):
    async with env.c.db.sessionmaker() as s, s.begin():
        s.add_all([Farmer(wa_id="+254700000001"), Farmer(wa_id="+254700000002")])
    data = make_image()
    from app.enums import IdentityKind
    m1, m2 = env.add_media(data=data), env.add_media(data=data)
    async with env.c.db.sessionmaker() as s, s.begin():
        fa = (await s.execute(select(Farmer).where(Farmer.wa_id == "+254700000001"))).scalar_one()
        fb = (await s.execute(select(Farmer).where(Farmer.wa_id == "+254700000002"))).scalar_one()
        await env.c.identity.ingest(s, farmer_id=fa.id, country="KE", kind=IdentityKind.ID_FRONT,
                                    id_document_type="KENYA_ID", media_id=m1, attempt=1)
        with pytest.raises(IdentityRejected) as e:
            await env.c.identity.ingest(s, farmer_id=fb.id, country="KE", kind=IdentityKind.ID_FRONT,
                                        id_document_type="KENYA_ID", media_id=m2, attempt=1)
        assert e.value.reason == "duplicate"


# ------------------------------------------------------------------ selfie challenge
async def test_selfie_is_asked_with_a_random_challenge_and_stored_with_it(env):
    await env.register_until("id")
    d = await draft(env)
    n = d["selfie_challenge"]
    assert 1 <= n <= 5 and d["selfie_challenge_at"]
    assert f"*{n} finger" in env.graph.texts()[-1] and "front camera" in env.graph.texts()[-1]
    await env.identity_image()
    (row,) = await identity_rows(env, IdentityDocument.kind == "SELFIE")
    assert row.challenge == f"{n} fingers" and row.challenge_issued_at and row.id_document_type is None
    assert "selfie has been received" in env.graph.texts()[-1]
    assert (await draft(env))["selfie_doc"] == str(row.id)
    assert await env.step() == "REVIEW"


async def test_expired_challenge_issues_a_new_one_and_does_not_accept_the_selfie(env):
    await env.register_until("id")
    old = (await draft(env))["selfie_challenge"]
    await age_challenge(env, minutes=30)
    await env.identity_image()
    d = await draft(env)
    assert await identity_rows(env, IdentityDocument.kind == "SELFIE") == []
    assert d["selfie_challenge"] != old and d["selfie_doc"] is None and d["selfie_attempts"] == 0
    assert f"*{d['selfie_challenge']} finger" in env.graph.texts()[-1] and "new challenge" in env.graph.texts()[-1]
    await env.identity_image()  # within time now
    assert len(await identity_rows(env, IdentityDocument.kind == "SELFIE")) == 1


async def test_failed_selfie_gets_a_new_challenge_on_each_retry(env):
    await env.register_until("id")
    first = (await draft(env))["selfie_challenge"]
    await env.identity_image(data=b"not an image")
    second = (await draft(env))["selfie_challenge"]
    assert second != first and f"*{second} finger" in env.graph.texts()[-1]
    await env.identity_image(data=b"not an image")
    assert (await draft(env))["selfie_challenge"] != second
    await env.identity_image(data=b"not an image")  # third failure
    d = await draft(env)
    assert d["selfie_needs_help"] is True and await env.step() == "REVIEW"


# ------------------------------------------------------------------ submission statuses
async def test_both_received_are_recorded_at_submit(env):
    await env.register_until("selfie")
    summary = env.graph.texts()[-1]
    assert "*ID document:* received ✅" in summary and "*Selfie:* received ✅" in summary
    await env.button(M.BTN_SUBMIT, "Submit")
    f = await env.farmer()
    assert f.status == "pending_review" and (f.id_document_status, f.selfie_status) == ("RECEIVED", "RECEIVED")


async def test_skipped_identity_is_recorded_as_deferred(env):
    await env.register_until("selfie", skip_identity=True)
    summary = env.graph.texts()[-1]
    assert "*ID document:*" in summary and "received" not in summary.split("*ID document:*")[1].split("\n")[0]
    await env.button(M.BTN_SUBMIT, "Submit")
    f = await env.farmer()
    assert (f.id_document_status, f.selfie_status) == ("DEFERRED", "DEFERRED") and f.status == "pending_review"


async def test_needs_help_is_recorded_at_submit(env):
    await to_id_step(env)
    for _ in range(3):
        await env.identity_image(data=b"not an image")
    await env.identity_image()  # selfie
    await env.button(M.BTN_SUBMIT, "Submit")
    f = await env.farmer()
    assert (f.id_document_status, f.selfie_status) == ("NEEDS_HELP", "RECEIVED")


async def test_photo_sent_at_review_is_refused_and_nothing_is_stored(env):
    await env.register_until("selfie")
    assert await env.step() == "REVIEW"
    before = len(await identity_rows(env))
    await env.identity_image()
    assert M.WRONG_TYPE in env.graph.texts()[-1]
    assert len(await identity_rows(env)) == before and await env.step() == "REVIEW"


async def test_id_can_be_replaced_from_the_review(env):
    await env.register_until("selfie")
    await env.button(M.BTN_EDIT, "Edit")
    await env.list_reply("edit_id_document", "ID document")
    assert await env.step() == "COLLECT_ID_DOCUMENT"
    await env.identity_image()
    assert await env.step() == "REVIEW"
    await env.button(M.BTN_SUBMIT, "Submit")
    accepted = await identity_rows(env, IdentityDocument.kind == "ID_FRONT", IdentityDocument.status == "ACCEPTED")
    assert len(accepted) >= 1 and (await env.farmer()).id_document_status == "RECEIVED"


async def test_needs_info_on_the_selfie_asks_only_for_a_new_selfie(env):
    await env.register_until("submit")
    f = await env.farmer()
    r = await env.client.post(f"/api/admin/farmers/{f.id}/review", headers=ADMIN,
                              json={"action": "request_info", "fields": ["selfie"], "note": "Selfie is too dark"})
    assert r.status_code == 200
    await env.button(M.BTN_FARMER_UPDATE, "Update details")
    assert await env.step() == "COLLECT_SELFIE"
    await env.identity_image()
    assert await env.step() == "REVIEW"
    await env.button(M.BTN_SUBMIT, "Submit")
    f = await env.farmer()
    assert f.status == "pending_review" and f.selfie_status == "RECEIVED"


# ------------------------------------------------------------------ consent / prompts
async def test_consent_text_mentions_id_photo_and_selfie(env):
    await env.text("Hi")
    body = env.graph.texts()[-1]
    assert "photo of your ID" in body and "selfie" in body and "kept private" in body and "Do you agree?" in body


async def test_asking_for_id_never_requests_a_number(env):
    await to_id_step(env)
    assert "don't type the ID number" in env.graph.texts()[-1]


# ------------------------------------------------------------------ nothing identity-related reaches Claude
async def test_identity_data_never_appears_in_claude_prompts(env):
    await env.register_until("address")
    await env.text("my number is 123456789")  # redacted before anything is stored or sent on
    await env.identity_image()
    await env.identity_image()
    await env.button(M.BTN_SUBMIT, "Submit")
    f = await env.farmer()
    await env.client.post(f"/api/admin/farmers/{f.id}/review", headers=ADMIN, json={"action": "approve"})
    assert env.claude.contexts == []  # the registration never called Claude
    env.claude.push(make_ai(Intent.GENERAL_QUESTION, text="We keep it private."))
    await env.text("why did you need a selfie?")  # menu free text: the only place Claude is used
    rows = await identity_rows(env)
    secrets_ = ["123456789", "identity/", *(str(r.id) for r in rows), *(r.storage_key for r in rows),
                *(r.sha256 for r in rows), *(r.wa_media_id for r in rows)]
    (ctx,) = env.claude.contexts
    blob = build_user_message(ctx) + repr(ctx)
    for s in secrets_:
        assert s not in blob
    assert "[sent a photo]" in repr(ctx.history)  # a placeholder, never the content or a reference
    assert not hasattr(ctx, "images")


# ------------------------------------------------------------------ admin view
async def test_admin_sees_identity_status_and_metadata_but_no_storage_keys(env):
    await env.register_until("id")
    await env.button(M.BTN_SKIP, "Skip")
    await env.button(M.BTN_SUBMIT, "Submit")
    f = await env.farmer()
    r = await env.client.get("/api/admin/farmers", params={"status": "pending_review"}, headers=ADMIN)
    item = r.json()["items"][0]
    assert (item["id_document_status"], item["selfie_status"]) == ("RECEIVED", "DEFERRED")
    body = (await env.client.get(f"/api/admin/farmers/{f.id}", headers=ADMIN)).json()
    assert sorted(d["kind"] for d in body["identity_documents"]) == ["ID_FRONT"]
    assert all(d["status"] == "ACCEPTED" and "storage_key" not in d for d in body["identity_documents"])
    keys = [d.storage_key for d in await identity_rows(env)]
    assert keys and not any(k in str(body) for k in keys)  # never the storage key; a signed, short-lived link
    link = body["identity_documents"][0]["file"]
    assert link["preview"] == "image" and link["url"].startswith("/api/admin/files/identity/")


# ------------------------------------------------------------------ deletion
async def test_data_deletion_removes_identity_images_from_storage(env):
    from app.services import farmer_service
    await env.register_until("submit")
    rows = await identity_rows(env)
    root = Path(env.c.identity.storage.root)
    assert len(rows) == 2 and all((root / r.storage_key).exists() for r in rows)
    f = await env.farmer()
    async with env.c.db.sessionmaker() as s, s.begin():
        farmer = await s.get(Farmer, f.id)
        with pytest.raises(RuntimeError):  # refuses to run without the service that can delete the images
            await farmer_service.anonymize_farmer(s, farmer, env.c.storage)
    async with env.c.db.sessionmaker() as s, s.begin():
        farmer = await s.get(Farmer, f.id)
        await farmer_service.anonymize_farmer(s, farmer, env.c.storage, identity=env.c.identity)
    assert not any((root / r.storage_key).exists() for r in rows)
    assert await identity_rows(env) == []
    f = await env.farmer(f"deleted:{f.id}")
    assert (f.id_document_status, f.selfie_status) == ("NOT_PROVIDED", "NOT_PROVIDED")


async def test_cancelling_registration_deletes_uploaded_identity_images(env):
    await env.register_until("selfie")
    rows = await identity_rows(env)
    root = Path(env.c.identity.storage.root)
    assert rows and all((root / r.storage_key).exists() for r in rows)
    await env.text("cancel")
    await env.button(M.BTN_CANCEL_YES, "Yes")
    assert await identity_rows(env) == [] and not any((root / r.storage_key).exists() for r in rows)


# ------------------------------------------------------------------ other behaviour
async def test_reply_guard_blocks_claude_judging_identity_or_repeating_numbers():
    from app.workflows.reply_guard import check_reply
    for text, reason in [
        ("Your ID looks genuine, thank you!", "judges_identity_document"),
        ("Great, your selfie matches your ID.", "judges_identity_document"),
        ("Thanks, I noted 1234 5678 9012.", "repeats_long_number"),
    ]:
        assert check_reply(text) == (False, reason)
    assert check_reply("Got it. Our team will check your ID and selfie.")[0]


def test_redaction_unit():
    from app.workflows.redaction import redact_id_numbers
    assert redact_id_numbers("5 acres of maize") == ("5 acres of maize", False)
    assert redact_id_numbers("2.5 hectares, 12 bags") == ("2.5 hectares, 12 bags", False)
    assert redact_id_numbers("it is 1234-5678-9012 ok")[1] and "1234" not in redact_id_numbers("1234-5678-9012")[0]
    assert redact_id_numbers("ABCDE1234F")[1] and redact_id_numbers("")[1] is False


# ------------------------------------------------------------------ migrations
def _alembic(db: Path, *args: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "DATABASE_URL": f"sqlite+aiosqlite:///{db.as_posix()}"}
    root = Path(__file__).resolve().parent.parent
    return subprocess.run([sys.executable, "-m", "alembic", *args], cwd=root, env=env, capture_output=True, text=True)


def _tables_and_farmer_cols(db: Path):
    import sqlite3
    with sqlite3.connect(db) as c:
        tables = {r[0] for r in c.execute("select name from sqlite_master where type='table'")}
        cols = {r[1] for r in c.execute("pragma table_info(farmers)")}
    return tables, cols


NEW_TABLES = {"farmers", "farmer_organizations", "crops", "crop_varieties", "crop_registrations",
              "crop_registration_history", "review_actions", "media", "conversation_sessions", "identity_documents",
              "messages"}
OLD_TABLES = {"farms", "farmer_crops", "harvests", "farm_documents", "verifications", "conversations"}


def test_migrations_on_a_fresh_database_reach_the_new_schema_and_reverse(tmp_path):
    db = tmp_path / "fresh.db"
    r = _alembic(db, "upgrade", "head")
    assert r.returncode == 0, r.stderr
    tables, cols = _tables_and_farmer_cols(db)
    assert NEW_TABLES <= tables and not (OLD_TABLES & tables)
    assert {"status", "farmer_type", "address_text", "address_lat", "address_lng", "consent_text_version"} <= cols
    assert not ({"state", "district", "village"} & cols)
    assert _alembic(db, "upgrade", "head").returncode == 0  # idempotent
    r = _alembic(db, "downgrade", "0006")
    assert r.returncode == 0, r.stderr
    tables, cols = _tables_and_farmer_cols(db)
    assert OLD_TABLES <= tables and "crop_registrations" not in tables and "registration_status" in cols
    r = _alembic(db, "upgrade", "head")
    assert r.returncode == 0, r.stderr
    assert NEW_TABLES <= _tables_and_farmer_cols(db)[0]


def test_migration_0007_refuses_to_run_when_the_old_tables_have_rows(tmp_path):
    import sqlite3
    db = tmp_path / "busy.db"
    assert _alembic(db, "upgrade", "head").returncode == 0
    assert _alembic(db, "downgrade", "0006").returncode == 0
    with sqlite3.connect(db) as c:
        c.execute("insert into farmers (id, wa_id, consent_given, registration_status, verification_status, "
                  "id_document_status, selfie_status, opted_out, created_at, updated_at) values "
                  "('a', '+1', 0, 'IN_PROGRESS', 'NOT_SUBMITTED', 'NOT_PROVIDED', 'NOT_PROVIDED', 0, "
                  "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)")
    r = _alembic(db, "upgrade", "head")
    assert r.returncode != 0 and "farmers (1 rows)" in r.stderr and "Nothing was changed" in r.stderr
    tables, cols = _tables_and_farmer_cols(db)
    assert "registration_status" in cols and "farm_documents" in tables  # untouched
    with sqlite3.connect(db) as c:
        assert c.execute("select version_num from alembic_version").fetchone() == ("0006",)
        assert c.execute("select count(*) from farmers").fetchone() == (1,)  # no data deleted


def test_migration_0008_refuses_when_a_farmer_still_has_a_county_and_runs_when_empty(tmp_path):
    import sqlite3
    db = tmp_path / "addr.db"
    assert _alembic(db, "upgrade", "head").returncode == 0
    assert _alembic(db, "downgrade", "0007").returncode == 0
    tables, cols = _tables_and_farmer_cols(db)
    assert {"state", "district", "village"} <= cols and "address_text" not in cols
    with sqlite3.connect(db) as c:
        c.execute("insert into farmers (id, wa_id, consent_given, status, language, country, state, "
                  "id_document_status, selfie_status, opted_out, created_at, updated_at) values "
                  "('a', '+254700000001', 1, 'in_progress', 'en', 'KE', 'Nakuru', 'NOT_PROVIDED', 'NOT_PROVIDED', 0, "
                  "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)")
    r = _alembic(db, "upgrade", "head")
    assert r.returncode != 0 and "0008" in r.stderr and "Nothing was changed" in r.stderr
    with sqlite3.connect(db) as c:
        assert c.execute("select version_num from alembic_version").fetchone() == ("0007",)
        assert c.execute("select state from farmers").fetchone() == ("Nakuru",)  # no data deleted
        c.execute("update farmers set state = null")
    r = _alembic(db, "upgrade", "head")  # nothing to lose: runs, the farmer row stays
    assert r.returncode == 0, r.stderr
    tables, cols = _tables_and_farmer_cols(db)
    assert {"address_text", "address_lat", "address_lng"} <= cols and "state" not in cols
    with sqlite3.connect(db) as c:
        assert c.execute("select count(*) from farmers").fetchone() == (1,)


def test_pdf_render_scale_makes_a_card_sized_page_readable():
    from app.services.face_verify_service import pdf_render_scale
    card_w, card_h = 85.6 / 25.4 * 72, 54 / 25.4 * 72  # an ID-card-sized page, in points
    assert min(card_w, card_h) * 2 < 500  # the old fixed scale 2: ~485 x 306 px, "too small to read"
    s = pdf_render_scale(card_w, card_h)
    assert min(card_w, card_h) * s >= 1200 and max(card_w, card_h) * s <= 4000
    assert pdf_render_scale(595, 842) == pytest.approx(2.0167, rel=1e-3)  # A4: just enough, not huge
    assert max(5000, 300) * pdf_render_scale(5000, 300) <= 4000  # very long pages are capped


async def test_a_card_sized_pdf_id_is_accepted_and_not_too_small(env):
    await to_id_step(env)
    buf = io.BytesIO()
    Image.open(io.BytesIO(make_image((1012, 638)))).save(buf, format="PDF", resolution=300)  # page ~ 86 x 54 mm
    await env.document(mime="application/pdf", data=buf.getvalue())
    (row,) = await identity_rows(env)
    assert row.status == "ACCEPTED" and row.mime_type == "image/png"
    assert min(row.quality_result["width"], row.quality_result["height"]) >= 1200
    assert "low_resolution" not in row.quality_result
    assert await env.step() == "COLLECT_SELFIE"


def test_id_and_selfie_prompts_use_the_attach_wording():
    from app.schemas.conversation import Draft
    from app.workflows import identity_flow

    d = Draft()
    identity_flow.ensure_single_type(d)
    front = M.id_prompt(d).body
    assert "front* of your Kenyan National ID card: tap 📎 (Attach) → Camera or Gallery" in front
    assert "all 4 corners showing" in front
    selfie = M.selfie_prompt(Draft(selfie_challenge=3)).body
    # a selfie must be live: Camera only (a gallery image or file is refused), still the front camera
    assert "tap 📎 (Attach) → Camera and take it now with your front camera" in selfie and "*3 finger" in selfie
    assert "Gallery" not in selfie
