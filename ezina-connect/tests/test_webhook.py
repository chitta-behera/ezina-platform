"""Webhook verification, signatures, parsing, persistence, dedupe, ordering, statuses (spec tests 1-8)."""

from app.models import Media, Message
from app.workflows import messages as M
from tests.conftest import E164, VERIFY_TOKEN


# 1. verification ----------------------------------------------------------------
async def test_verify_valid_token(env):
    r = await env.client.get("/webhook", params={"hub.mode": "subscribe", "hub.verify_token": VERIFY_TOKEN, "hub.challenge": "1234"})
    assert r.status_code == 200 and r.text == "1234"


async def test_verify_invalid_token(env):
    r = await env.client.get("/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "nope", "hub.challenge": "1"})
    assert r.status_code == 403


# 2. signatures ------------------------------------------------------------------
async def test_signature_invalid_missing_and_valid(env):
    p = env.fixture("text")
    assert (await env.post(p, secret="wrong")).status_code == 401
    assert (await env.post(p, signed=False)).status_code == 401
    assert await env.all(Message) == []  # nothing persisted for rejected requests
    assert (await env.post(p)).status_code == 200


# 3. text ------------------------------------------------------------------------
async def test_incoming_text_persisted_normalised_and_processed(env):
    p = env.fixture("text", msg_id="wamid.T1")
    assert (await env.post(p)).status_code == 200
    (m,) = await env.all(Message, Message.direction == "INBOUND")
    assert m.wa_id == E164 and m.wa_message_id == "wamid.T1" and m.type == "text"
    assert m.content["text"] == "Hi" and m.content["profile_name"] == "John M"
    assert m.processing_status == "processed"
    assert "Welcome to Ezina" in env.graph.texts()[0]
    assert await env.farmer() is None  # nothing about the farmer is stored before consent
    await env.button(M.BTN_CONSENT_YES, "Yes")
    assert (await env.farmer()).profile_name == "John M"


# 4. location (the crop field pin) ----------------------------------------------
async def test_incoming_location_saved_to_crop_answers(env):
    await env.approved_farmer()
    await env.crop_until("crop")
    await env.location(lat=-0.3031, lon=36.08)
    a = await env.answers()
    assert (a["latitude"], a["longitude"], a["location_accuracy"]) == (-0.3031, 36.08, None)
    assert await env.step() == "AREA_VALUE"


async def test_invalid_location_rejected(env):
    await env.approved_farmer()
    await env.crop_until("crop")
    await env.location(lat=95.0, lon=10.0)
    assert (await env.answers())["latitude"] is None and await env.step() == "FARM_LOCATION"
    assert "didn't look right" in env.graph.texts()[-1]


async def test_location_where_none_is_asked_is_refused(env):
    await env.register_until("consent")
    await env.location()
    assert await env.step() == "NAME" and M.WRONG_TYPE in env.graph.texts()[-1]


# 5. image + media download/storage ---------------------------------------------
async def test_crop_photo_downloaded_validated_and_stored(env, settings):
    await env.approved_farmer()
    await env.crop_until("photo1")
    (doc,) = await env.all(Media)
    assert doc.purpose == "crop_photo" and doc.mime_type == "image/jpeg" and doc.owner_type == "farmer"
    assert doc.size > 0 and len(doc.sha256) == 64 and doc.deleted_at is None
    from pathlib import Path
    assert (Path(settings.media_local_dir) / doc.storage_key).exists()


async def test_image_with_bad_mime_rejected(env):
    await env.approved_farmer()
    await env.crop_until("sale")
    env.graph.media["BAD"] = ("application/zip", b"PK")
    await env.image(media_id="BAD")
    assert await env.all(Media) == []
    assert await env.step() == "CROP_PHOTOS"


async def test_image_before_consent_is_not_downloaded(env):
    await env.text("Hi")
    await env.image()
    assert not [r for r in env.graph.requests if r.method == "GET"]
    assert await env.farmer() is None


# 6. interactive replies ---------------------------------------------------------
async def test_button_and_list_replies(env):
    await env.register_until("name")
    assert env.graph.last()["interactive"]["type"] == "list"  # five farmer types: a list
    await env.list_reply("opt_individual", "Individual farmer")
    assert await env.step() == "ADDRESS"
    await env.button(M.BTN_BACK, "Back")  # a stale Back button from an older message still works
    assert await env.step() == "FARMER_TYPE"


# 7. status callbacks ------------------------------------------------------------
async def test_status_callbacks_update_outbound_and_never_regress(env):
    await env.text("Hi")
    (out,) = await env.all(Message, Message.direction == "OUTBOUND")
    assert out.status == "sent" and out.wa_message_id
    for name, expected in [("status_delivered", "delivered")]:
        await env.post(env.fixture(name, wamid=out.wa_message_id))
        assert (await env._one(Message, Message.id == out.id)).status == expected
    # a 'sent' arriving late must not overwrite 'delivered'
    late = env.fixture("status_delivered", wamid=out.wa_message_id)
    late["entry"][0]["changes"][0]["value"]["statuses"][0]["status"] = "sent"
    await env.post(late)
    assert (await env._one(Message, Message.id == out.id)).status == "delivered"
    await env.post(env.fixture("status_failed", wamid=out.wa_message_id))
    row = await env._one(Message, Message.id == out.id)
    assert row.status == "failed" and "131047" in row.error


# 8. duplicates ------------------------------------------------------------------
async def test_duplicate_message_processed_once(env):
    p = env.fixture("text", msg_id="wamid.DUP")
    await env.post(p)
    await env.post(p)
    assert len(await env.all(Message, Message.wa_message_id == "wamid.DUP")) == 1
    assert len(env.graph.sent) == 1


# 9. out of order ----------------------------------------------------------------
async def test_older_message_arriving_late_is_ignored_for_state(env):
    await env.register_until("consent")
    await env.text("Newer Name", ts=2_000_000_000)
    n_sent = len(env.graph.sent)
    await env.text("Older Name", ts=1_900_000_000)  # an earlier WhatsApp timestamp, arriving afterwards
    assert (await env.answers())["full_name"] == "Newer Name"
    assert len(env.graph.sent) == n_sent  # no reply to the stale message
    stale = await env._one(Message, Message.content["text"].as_string() == "Older Name")
    assert stale.processing_status == "processed"


async def test_messages_processed_in_timestamp_order_per_farmer(env):
    """Two pending messages are handled oldest-first regardless of insertion order."""
    from app.database import utcnow
    from datetime import timedelta
    async with env.c.db.sessionmaker() as s, s.begin():
        base = utcnow()
        for i, (mid, ts) in enumerate([("wamid.B", base), ("wamid.A", base - timedelta(seconds=30))]):
            s.add(Message(wa_id=E164, direction="INBOUND", wa_message_id=mid, type="text",
                          content={"text": "Hi" if mid == "wamid.A" else "yes"}, wa_timestamp=ts,
                          status="received", processing_status="received"))
    await env.app.state.processor.process_farmer(E164)
    done = await env.all(Message, Message.direction == "INBOUND")
    assert {m.wa_message_id: m.processing_status for m in done} == {"wamid.A": "processed", "wamid.B": "processed"}
    assert "Welcome to Ezina" in env.graph.texts()[0]  # the older 'Hi' was handled first


# unsupported types --------------------------------------------------------------
async def test_unsupported_type_persisted_and_politely_declined(env):
    await env.post(env.fixture("audio"))
    (m,) = await env.all(Message, Message.direction == "INBOUND")
    assert m.type == "audio" and m.processing_status == "processed"
    assert "Welcome to Ezina" in env.graph.texts()[0]  # a first message of any kind starts with consent
    await env.post(env.fixture("audio"))
    assert M.UNSUPPORTED_MEDIA in env.graph.texts()[-1]


# recovery -----------------------------------------------------------------------
async def test_startup_recovery_reprocesses_unprocessed_messages(env):
    from app.database import utcnow
    async with env.c.db.sessionmaker() as s, s.begin():
        s.add(Message(wa_id=E164, direction="INBOUND", wa_message_id="wamid.LOST", type="text",
                      content={"text": "Hi"}, wa_timestamp=utcnow(), status="received", processing_status="processing"))
    assert await env.app.state.processor.recover() == 1
    await env.app.state.processor.drain()
    m = await env._one(Message, Message.wa_message_id == "wamid.LOST")
    assert m.processing_status == "processed" and env.graph.sent


async def test_health(env):
    r = await env.client.get("/health")
    assert r.status_code == 200 and r.json()["database"] == "ok"


async def test_the_welcome_tells_the_farmer_about_typed_back_and_cancel(env):
    await env.text("Hi")
    body = env.graph.texts()[0]
    assert "You can type BACK at any time to go to the previous question, or CANCEL to stop." in body
    assert body.index("CANCEL to stop") < body.index("Do you agree?") and len(body) <= 1024  # WhatsApp button body limit
    assert env.graph.last_buttons() == ["consent_yes", "consent_no"]
