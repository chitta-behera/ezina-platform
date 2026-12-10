"""Buyer matches on WhatsApp: the farmer_match_notifications outbox (written by ezina-core) is sent by the notifier
(interactive inside the 24h window, template outside it, re-checked before sending), and the Interested / Not
interested buttons are relayed to ezina-core's internal API with the service token."""
from __future__ import annotations

import json
import uuid

import httpx
import pytest
from pydantic import SecretStr

from app.database import utcnow
from app.models import FarmerMatchNotification
from app.services.core_client import CoreClient
from app.services.review_notifier import ReviewNotifier
from app.workflows import messages as M

PAYLOAD = {"crop": "Maize", "crop_variety": "Maize (Any variety)", "your_crop": "Maize, harvest Mar 2027",
           "buyer": "Verified buyer", "buyer_type": "Processor", "district": "Nairobi City", "grade": "Any",
           "quantity": "1–2 tonnes", "price": "KSh 9.80–KSh 10.50/kg", "delivery": "15 Mar 2027",
           "fulfilment": "Buyer collects", "payment_terms": "On delivery", "reasons": []}


class CoreMock:
    def __init__(self):
        self.calls: list[tuple[httpx.Request, dict]] = []
        self.reply: httpx.Response | Exception = httpx.Response(
            200, json={"status": "farmer_interested", "farmer_response": "interested"})

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.calls.append((request, json.loads(request.content)))
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


@pytest.fixture
def core(env):
    mock = CoreMock()
    env.c.settings.core_internal_url = "http://core.test"
    env.c.settings.core_internal_token = SecretStr("svc-token")
    env.c.core = CoreClient(env.c.settings, client=httpx.AsyncClient(transport=httpx.MockTransport(mock.handler)))
    env.c.settings.whatsapp_template_match_found = "ezina_match_found"
    env.c.settings.whatsapp_template_match_connected = "ezina_match_connected"
    return mock


async def queue(env, farmer_id, crop_id, kind="match_found", payload=None) -> uuid.UUID:
    mid = uuid.uuid4()
    async with env.c.db.sessionmaker() as s, s.begin():
        s.add(FarmerMatchNotification(farmer_id=farmer_id, match_id=mid, crop_registration_id=crop_id, kind=kind,
                                      payload=payload or {**PAYLOAD, "match_id": str(mid)}, status="pending",
                                      attempts=0, next_attempt_at=utcnow()))
    await ReviewNotifier(env.c).process_due()
    return mid


async def notes(env):
    return list(await env.all(FarmerMatchNotification))


async def approved_crop(env):
    f = await env.approved_farmer()
    crop = await env.register_crop()
    await env.decide("crop", crop.id, "approve")
    return f, crop


async def test_match_message_shows_the_offer_without_buyer_contact(env, core):
    f, crop = await approved_crop(env)
    mid = await queue(env, f.id, crop.id)
    last = env.graph.last()
    text = last["interactive"]["body"]["text"]
    assert "A verified buyer is looking for Maize (Any variety)" in text and "Price: KSh 9.80–KSh 10.50/kg" in text
    assert "Buyer's area: Nairobi City" in text and "only if you both say yes" in text
    assert env.graph.last_buttons() == [f"{M.MATCH_YES_PREFIX}{mid}", f"{M.MATCH_NO_PREFIX}{mid}"]
    (n,) = await notes(env)
    assert (n.status, n.result, n.attempts) == ("sent", "sent:interactive", 1)


async def test_outside_the_window_the_template_carries_the_buttons(env, core):
    f, crop = await approved_crop(env)

    async def close_window(s):
        from app.models import ConversationSession
        await s.execute(ConversationSession.__table__.update().values(last_inbound_at=None))
        await s.commit()
    await env.db(close_window)
    mid = await queue(env, f.id, crop.id)
    tpl = env.graph.last()["template"]
    assert tpl["name"] == "ezina_match_found"
    body = [p["text"] for p in tpl["components"][0]["parameters"]]
    assert body == ["Maize (Any variety)", "Verified buyer", "1–2 tonnes", "KSh 9.80–KSh 10.50/kg", "15 Mar 2027",
                    "Nairobi City"]
    assert [c["parameters"][0]["payload"] for c in tpl["components"][1:]] == [
        f"{M.MATCH_YES_PREFIX}{mid}", f"{M.MATCH_NO_PREFIX}{mid}"]


async def test_a_crop_no_longer_eligible_is_not_offered(env, core):
    f, crop = await approved_crop(env)

    async def delete(s):
        from app.models import CropRegistration
        await s.execute(CropRegistration.__table__.update().values(deleted_at=utcnow()))
        await s.commit()
    await env.db(delete)
    n_sent = len(env.graph.sent)
    await queue(env, f.id, crop.id)
    (n,) = await notes(env)
    assert (n.status, n.result) == ("skipped", "skipped:not_eligible") and len(env.graph.sent) == n_sent


async def test_opted_out_farmers_get_nothing(env, core):
    f, crop = await approved_crop(env)
    await env.text("STOP")
    n_sent = len(env.graph.sent)
    await queue(env, f.id, crop.id)
    (n,) = await notes(env)
    assert (n.status, n.result) == ("skipped", "skipped:opted_out") and len(env.graph.sent) == n_sent


@pytest.mark.parametrize("bid,response,reply,text", [
    ("yes", "interested", {"status": "farmer_interested", "farmer_response": "interested"}, M.MATCH_INTERESTED),
    ("yes", "interested", {"status": "both_interested", "farmer_response": "interested"}, M.MATCH_BOTH_INTERESTED),
    ("no", "not_interested", {"status": "declined", "farmer_response": "not_interested"}, M.MATCH_NOT_INTERESTED),
    ("yes", "interested", {"status": "declined", "farmer_response": "not_interested"}, M.MATCH_ALREADY_ANSWERED),
])
async def test_the_buttons_are_relayed_to_ezina_core(env, core, bid, response, reply, text):
    f, crop = await approved_crop(env)
    mid = await queue(env, f.id, crop.id)
    core.reply = httpx.Response(200, json={"match_id": str(mid), **reply})
    prefix = M.MATCH_YES_PREFIX if bid == "yes" else M.MATCH_NO_PREFIX
    await env.quick_reply(f"{prefix}{mid}", "Interested" if bid == "yes" else "Not interested")
    ((req, body),) = core.calls
    assert str(req.url) == f"http://core.test/internal/matches/{mid}/farmer-response"
    assert req.headers["authorization"] == "Bearer svc-token"
    assert body == {"wa_id": f.wa_id, "response": response}
    assert env.graph.texts()[-1] == text


async def test_the_answer_works_in_the_middle_of_a_flow(env, core):
    f, crop = await approved_crop(env)
    mid = await queue(env, f.id, crop.id)
    await env.crop_until("area")
    step = await env.step()
    await env.button(f"{M.MATCH_YES_PREFIX}{mid}", "Interested")
    assert env.graph.texts()[-1] == M.MATCH_INTERESTED and await env.step() == step  # the flow is untouched


@pytest.mark.parametrize("reply,text", [
    (httpx.Response(409, json={"detail": {"code": "not_eligible", "message": "x"}}), M.MATCH_CLOSED),
    (httpx.Response(404, json={"detail": {"code": "not_found", "message": "x"}}), M.MATCH_CLOSED),
    (httpx.Response(500, text="boom"), M.MATCH_TRY_LATER),
    (httpx.ConnectError("down"), M.MATCH_TRY_LATER),
])
async def test_core_refusals_and_outages(env, core, reply, text):
    f, crop = await approved_crop(env)
    mid = await queue(env, f.id, crop.id)
    core.reply = reply
    await env.button(f"{M.MATCH_YES_PREFIX}{mid}", "Interested")
    assert env.graph.texts()[-1] == text


async def test_no_token_means_no_call(env, core):
    f, crop = await approved_crop(env)
    env.c.settings.core_internal_token = SecretStr("")
    await env.button(f"{M.MATCH_YES_PREFIX}{uuid.uuid4()}", "Interested")
    assert core.calls == [] and env.graph.texts()[-1] == M.MATCH_TRY_LATER
    await env.button(f"{M.MATCH_YES_PREFIX}not-a-uuid", "Interested")
    assert env.graph.texts()[-1] == M.MATCH_CLOSED


async def test_connected_message_shares_the_buyer_contact(env, core):
    f, crop = await approved_crop(env)
    await queue(env, f.id, crop.id, kind="match_connected",
                payload={"crop": "Maize", "buyer_name": "Amina Otieno", "company": "Agro Ltd",
                         "phone": "+254712345678", "email": "amina@agro.co.ke"})
    text = env.graph.texts()[-1]
    assert text.startswith("You're connected! Amina Otieno (Agro Ltd) wants to buy your Maize.")
    assert "Phone: +254712345678" in text and "Email: amina@agro.co.ke" in text
