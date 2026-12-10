"""WhatsApp outbound behaviour, 24h window, retries, review notifications (spec tests 18-20)."""
from datetime import timedelta

import httpx
from sqlalchemy import select

from app.database import aware, utcnow
from app.models import ConversationSession, Message
from app.services.whatsapp_service import (
    TEXT_LIMIT, buttons_payload, list_payload, split_text, template_payload,
)
from tests.conftest import ADMIN_KEY, E164, WA_ID

H = {"X-API-Key": ADMIN_KEY}


# payload builders -----------------------------------------------------------------------
def test_text_split_respects_limit_and_loses_nothing():
    text = ("word " * 2000).strip()
    parts = split_text(text)
    assert len(parts) > 1 and all(len(p) <= TEXT_LIMIT for p in parts)
    assert " ".join(parts).split() == text.split()
    assert split_text("short") == ["short"]


def test_interactive_payload_limits():
    p = buttons_payload("+26771234567", "x" * 2000, [("a", "A very long button title indeed"), ("b", "B"), ("c", "C"), ("d", "D")])
    assert len(p["interactive"]["body"]["text"]) == 1024 and len(p["interactive"]["action"]["buttons"]) == 3
    assert len(p["interactive"]["action"]["buttons"][0]["reply"]["title"]) <= 20
    assert p["to"] == "26771234567"
    rows = [(f"r{i}", "T" * 40, None) for i in range(15)]
    lp = list_payload("+1", "body", "Choose", rows)
    assert len(lp["interactive"]["action"]["sections"][0]["rows"]) == 10


def test_template_payload():
    p = template_payload("+26771234567", "ezina_update", "en", ["hello"])
    assert p["template"]["components"][0]["parameters"][0]["text"] == "hello"
    p = template_payload("+26771234567", "crop_needs_info", "en", ["Maize", "note"], ["cropedit_1"])
    btn = [c for c in p["template"]["components"] if c["type"] == "button"]
    assert btn == [{"type": "button", "sub_type": "quick_reply", "index": "0",
                    "parameters": [{"type": "payload", "payload": "cropedit_1"}]}]


# 19. send errors / retry ----------------------------------------------------------------
async def _send(env, **body):
    return await env.client.post("/api/whatsapp/send", json=body, headers=H)


async def _open_window(env, wa_id=E164):
    from app.models import Farmer
    async with env.c.db.sessionmaker() as s, s.begin():
        f = Farmer(wa_id=wa_id, consent_given=True, consent_at=utcnow(), status="approved")
        s.add(f)
        await s.flush()
        s.add(ConversationSession(phone=wa_id, farmer_id=f.id, answers={}, last_inbound_at=utcnow()))
    return f.id


async def test_send_retries_on_429_and_5xx_with_backoff_then_succeeds(env):
    await _open_window(env)
    env.graph.fail_with = [httpx.Response(429, json={"error": {"code": 130429, "message": "rate"}}, headers={"retry-after": "0"}),
                           httpx.Response(503, json={"error": {"message": "unavailable"}})]
    r = await _send(env, to=WA_ID, text="hi")
    assert r.json()["status"] == "sent" and len(env.graph.sent) == 1
    assert len(env.graph.requests) == 3  # 2 failures + success


async def test_send_gives_up_after_max_retries(env):
    await _open_window(env)
    env.graph.fail_with = [httpx.Response(500, json={"error": {"message": "boom"}})] * 5
    r = await _send(env, to=WA_ID, text="hi")
    assert r.json()["status"] == "failed" and len(env.graph.requests) == env.c.settings.whatsapp_max_retries
    row = (await env.all(Message, Message.direction == "OUTBOUND"))[0]
    assert row.status == "failed" and row.wa_message_id is None


async def test_expired_token_is_not_retried_and_never_logged(env, caplog):
    await _open_window(env)
    env.graph.fail_with = [httpx.Response(401, json={"error": {"code": 190, "message": "Error validating access token"}})] * 5
    with caplog.at_level("DEBUG"):
        r = await _send(env, to=WA_ID, text="hi")
    assert r.json()["status"] == "failed" and len(env.graph.requests) == 1  # no endless retry
    assert any("token rejected" in rec.message for rec in caplog.records)
    assert "tok-SECRET" not in caplog.text


async def test_client_error_is_not_retried(env):
    await _open_window(env)
    env.graph.fail_with = [httpx.Response(400, json={"error": {"code": 131009, "message": "Parameter invalid"}})] * 3
    r = await _send(env, to=WA_ID, text="hi")
    assert r.json()["status"] == "failed" and len(env.graph.requests) == 1


# 18. 24-hour window + template fallback ------------------------------------------------
async def test_free_text_outside_window_without_template_is_blocked_not_sent(env):
    fid = await _open_window(env)
    async with env.c.db.sessionmaker() as s, s.begin():
        c = (await s.execute(select(ConversationSession))).scalars().one()
        c.last_inbound_at = utcnow() - timedelta(hours=25)
    r = await _send(env, to=WA_ID, text="hello")
    assert r.json()["status"] == "failed" and "24h" in r.json()["error"]
    assert env.graph.sent == []


async def test_outside_window_explicit_template_is_sent(env):
    await _open_window(env)
    async with env.c.db.sessionmaker() as s, s.begin():
        (await s.execute(select(ConversationSession))).scalars().one().last_inbound_at = utcnow() - timedelta(hours=30)
    r = await _send(env, to=WA_ID, template={"name": "ezina_update", "language": "en", "params": ["x"]})
    assert r.json()["status"] == "sent" and env.graph.last()["type"] == "template"


async def test_inside_window_text_is_sent_and_persisted_with_wamid(env):
    await _open_window(env)
    r = await _send(env, to=WA_ID, text="hello")
    assert r.json()["status"] == "sent"
    row = (await env.all(Message, Message.direction == "OUTBOUND"))[0]
    assert row.wa_message_id == r.json()["wa_message_id"] and row.content["text"] == "hello"


async def test_send_api_requires_key_and_valid_body(env):
    assert (await env.client.post("/api/whatsapp/send", json={"to": WA_ID, "text": "x"})).status_code == 401
    assert (await env.client.post("/api/whatsapp/send", json={"to": WA_ID, "text": "x"}, headers={"X-API-Key": "bad"})).status_code == 401
    assert (await _send(env, to="abc", text="x")).status_code == 422
    assert (await _send(env, to=WA_ID)).status_code == 422
    assert (await _send(env, to=WA_ID, text="x", template={"name": "t"})).status_code == 422


async def test_send_api_disabled_when_key_not_configured(env):
    env.c.settings.admin_api_key = type(env.c.settings.admin_api_key)("")
    r = await env.client.post("/api/whatsapp/send", json={"to": WA_ID, "text": "x"}, headers=H)
    assert r.status_code == 503


async def test_the_ops_review_api_is_no_longer_served_here(env):
    """It moved to ezina-core (/api/admin/... behind the console sign-in)."""
    for path in ("/api/admin/farmers", "/api/admin/crops", "/ops"):
        assert (await env.client.get(path, headers=H)).status_code == 404


# 20. review decisions (recorded by ezina-core) -> WhatsApp, from the review_notifications outbox ---------------
async def _registered(env):
    await env.register_until("submit")
    return (await env.farmer()).id


async def test_approval_is_sent_in_the_window_and_the_outbox_row_is_marked_sent(env):
    fid = await _registered(env)
    before = len(env.graph.sent)
    await env.decide("farmer", fid, "approve", note="Site visit done", ops_user="ops1")
    assert len(env.graph.sent) == before + 1
    assert env.graph.last()["type"] == "interactive" and "approved" in env.graph.texts()[-1].lower()
    (n,) = await env.notifications()
    assert (n.status, n.result, n.attempts) == ("sent", "sent:interactive", 1) and n.sent_at and n.message_id
    (msg,) = await env.all(Message, Message.id == n.message_id)
    assert msg.status == "sent" and msg.wa_id == E164


async def test_request_info_outside_window_uses_template_with_quick_reply(env):
    fid = await _registered(env)
    async with env.c.db.sessionmaker() as s, s.begin():
        (await s.execute(select(ConversationSession))).scalars().one().last_inbound_at = utcnow() - timedelta(days=3)
    await env.decide("farmer", fid, "request_info", fields=["selfie"], note="Photo unclear")
    sent = env.graph.last()
    assert sent["type"] == "template" and sent["template"]["name"] == "farmer_needs_info"
    comps = sent["template"]["components"]
    assert "Photo unclear" in comps[0]["parameters"][0]["text"]
    assert comps[1]["parameters"][0]["payload"] == "farmer_update"
    assert (await env.notifications())[0].result == "sent:template"
    await env.quick_reply("farmer_update", "Update details")  # the quick reply opens the update flow
    assert await env.step() == "COLLECT_SELFIE"


async def test_opted_out_farmer_is_not_notified(env):
    fid = await _registered(env)
    await env.text("STOP")
    before = len(env.graph.sent)
    await env.decide("farmer", fid, "reject", note="x")
    assert len(env.graph.sent) == before
    assert (await env.notifications())[0].status == "skipped"


async def test_a_failed_send_keeps_the_decision_and_is_retried_with_backoff(env, caplog):
    from app.services.review_notifier import ReviewNotifier
    fid = await _registered(env)
    before = len(env.graph.sent)
    env.graph.fail_with = [httpx.Response(500, json={"error": {"message": "boom"}})] * 3  # one attempt = 3 tries
    with caplog.at_level("WARNING"):
        await env.decide("farmer", fid, "approve")
    (n,) = await env.notifications()
    assert (n.status, n.attempts) == ("pending", 1) and "boom" in n.last_error
    assert aware(n.next_attempt_at) > utcnow() + timedelta(seconds=20)  # backoff: about 30 s
    assert (await env.farmer()).status == "approved"  # the review is saved whatever WhatsApp does
    assert any("will retry" in r.message for r in caplog.records)
    assert await ReviewNotifier(env.c).process_due() == 0  # not due yet
    async with env.c.db.sessionmaker() as s, s.begin():  # time passes
        from app.models import ReviewNotification
        (await s.get(ReviewNotification, n.id)).next_attempt_at = utcnow()
    assert await ReviewNotifier(env.c).process_due() == 1
    (n,) = await env.notifications()
    assert (n.status, n.attempts, n.last_error) == ("sent", 2, None) and len(env.graph.sent) == before + 1


async def test_the_notifier_gives_up_after_the_maximum_attempts(env, caplog):
    from app.models import ReviewNotification
    from app.services.review_notifier import ReviewNotifier
    fid = await _registered(env)
    env.graph.fail_with = [httpx.Response(500, json={"error": {"message": "boom"}})] * 100
    await env.decide("farmer", fid, "approve")
    for _ in range(env.c.settings.notify_max_attempts - 1):
        async with env.c.db.sessionmaker() as s, s.begin():
            (await s.get(ReviewNotification, (await env.notifications())[0].id)).next_attempt_at = utcnow()
        await ReviewNotifier(env.c).process_due()
    (n,) = await env.notifications()
    assert (n.status, n.result, n.attempts) == ("failed", "failed:gave_up", env.c.settings.notify_max_attempts)
    assert any("giving up" in r.message for r in caplog.records)


async def test_outside_the_window_without_a_template_fails_at_once_and_is_not_retried(env):
    fid = await _registered(env)
    env.c.settings.whatsapp_template_farmer_approved = ""
    async with env.c.db.sessionmaker() as s, s.begin():
        (await s.execute(select(ConversationSession))).scalars().one().last_inbound_at = utcnow() - timedelta(days=3)
    await env.decide("farmer", fid, "approve")
    (n,) = await env.notifications()
    assert (n.status, n.result, n.attempts) == ("failed", "failed:no_template", 1)


async def test_the_bot_stays_silent_during_a_handoff_until_ops_release_it(env):
    """The release itself is an ezina-core endpoint; here: the flag it clears."""
    from app.enums import Intent
    from tests.conftest import make_ai
    await env.approved_farmer()
    env.claude.push(make_ai(Intent.REQUEST_HUMAN_SUPPORT))
    await env.text("I want to talk to a person")
    assert (await env.sess()).handoff
    n = len(env.graph.sent)
    await env.text("hello?")
    assert len(env.graph.sent) == n  # the bot is silent during handoff
    async with env.c.db.sessionmaker() as s, s.begin():
        sess = (await s.execute(select(ConversationSession))).scalars().one()
        sess.handoff, sess.handoff_reason, sess.resume_step = False, None, None
    await env.text("hi")
    assert len(env.graph.sent) > n


async def test_anonymise_farmer_removes_personal_data(env):
    from app.models import CropRegistration, IdentityDocument, Media
    from app.services import farmer_service
    await env.approved_farmer()
    await env.register_crop()
    fid = (await env.farmer()).id
    async with env.c.db.sessionmaker() as s, s.begin():
        f = await s.get(type(await env.farmer()), fid)
        await farmer_service.anonymize_farmer(s, f, env.c.storage, identity=env.c.identity)
    f = await env.farmer(f"deleted:{fid}")
    assert f.full_name is None and f.address_text is None and f.deleted_at and f.anonymized_at and f.opted_out
    assert await env.all(Media) == [] and await env.all(IdentityDocument) == []
    (crop,) = await env.all(CropRegistration)
    assert crop.latitude is None and crop.deleted_at is not None


async def test_log_masking():
    from app.logging_config import mask_phone, scrub
    assert mask_phone("+26771234567") == "+26******567"
    s = scrub("to 26771234567 with Bearer abc.def-123 and access_token=XYZ123")
    assert "26771234567" not in s and "abc.def" not in s and "XYZ123" not in s


def test_the_review_field_groups_match_the_shared_definition():
    """ezina-core validates request_info against ezina_domain.review_fields; every group must map to steps here."""
    from app.workflows import crop_flow, farmer_flow
    from ezina_domain.review_fields import CROP_FIELD_LABELS, FARMER_FIELD_LABELS
    assert set(farmer_flow.GROUPS) == set(FARMER_FIELD_LABELS) and farmer_flow.GROUP_LABELS is FARMER_FIELD_LABELS
    assert set(crop_flow.GROUPS) == set(CROP_FIELD_LABELS) and crop_flow.GROUP_LABELS is CROP_FIELD_LABELS
