"""Farmer Registration over WhatsApp: consent, one question per message (no Back / Cancel buttons; typed words work),
the address question, country from the phone number, organization branch, review (Submit / Edit / Cancel), resume
after a pause, and routing by farmer status."""
from __future__ import annotations

from datetime import timedelta

from app.database import utcnow
from app.models import ConversationSession, Farmer, FarmerOrganization, Media
from app.workflows import messages as M
from tests.conftest import E164


def buttons(env) -> list[str]:
    return env.graph.last_buttons()


# ------------------------------------------------------------------ consent
async def test_first_message_asks_consent_and_stores_nothing(env):
    await env.text("Hi")
    assert buttons(env) == [M.BTN_CONSENT_YES, M.BTN_CONSENT_NO]
    assert await env.farmer() is None  # no personal data before consent
    assert (await env.sess()).current_flow == "farmer_registration"


async def test_consent_no_stores_nothing(env):
    await env.text("Hi")
    await env.button(M.BTN_CONSENT_NO, "No")
    assert await env.farmer() is None
    assert env.graph.texts()[-1] == M.CONSENT_DECLINED
    assert (await env.sess()).current_flow is None


async def test_consent_yes_creates_farmer_with_version_and_time(env):
    await env.register_until("consent")
    f = await env.farmer()
    assert f.consent_given and f.consent_text_version == M.CONSENT_TEXT_VERSION and f.consent_at is not None
    assert (f.status, f.language) == ("in_progress", "en")
    assert f.country == "BW"  # derived from the test number's calling code (+267), never asked
    assert "full name" in env.graph.texts()[-1]


async def test_language_and_country_are_never_asked(env):
    await env.register_until("submit", skip_identity=True)
    texts = " ".join(env.graph.texts()).lower()
    assert "which language" not in texts and "which country" not in texts
    assert "where do you farm" not in texts and "which county" not in texts and "sub-county" not in texts


async def test_country_is_derived_from_the_phone_number(env):
    for wa_id, country in (("254712345678", "KE"), ("919876543210", "IN")):
        await env.register_until("submit", skip_identity=True, wa_id=wa_id)
        assert (await env.farmer("+" + wa_id)).country == country


# ------------------------------------------------------------------ happy path, individual
async def test_individual_happy_path_submits_for_review(env):
    await env.register_until("selfie")
    review = env.graph.texts()[-1]
    assert "John Kamau" in review and "*Address:* Kiamba Village, Njoro, Nakuru" in review
    assert buttons(env) == [M.BTN_SUBMIT, M.BTN_EDIT, M.BTN_CANCEL]  # the only place with a Cancel button
    await env.button(M.BTN_SUBMIT, "Submit")
    f = await env.farmer()
    assert f.status == "pending_review" and f.submitted_at is not None
    assert (f.full_name, f.farmer_type, f.address_text, f.address_lat, f.country) == (
        "John Kamau", "individual", "Kiamba Village, Njoro, Nakuru", None, "BW")
    assert (f.id_document_status, f.selfie_status) == ("RECEIVED", "RECEIVED")
    assert env.graph.texts()[-1] == M.FARMER_SUBMITTED
    assert (await env.sess()).current_flow is None
    assert await env.all(FarmerOrganization) == []


async def test_one_question_per_message_without_back_or_cancel_buttons(env):
    await env.register_until("name")
    n = len(env.graph.sent)
    await env.text("Nakuru")  # not a farmer type: the question again
    assert len(env.graph.sent) == n + 1  # exactly one message per answer
    assert buttons(env) == ["opt_individual", "opt_group", "opt_cooperative", "opt_commercial", "opt_other"]
    await env.list_reply("opt_individual", "Individual farmer")
    last = env.graph.last()
    assert last["type"] == "text" and last["text"]["body"] == M.ADDRESS_QUESTION  # its own question, no buttons


async def test_no_question_shows_back_or_cancel_and_none_mentions_the_commands(env):
    await env.register_until("name")
    await env.list_reply("opt_cooperative", "Cooperative / FPO")
    for t in (env.ADDRESS, "Njoro Dairy Coop"):
        await env.text(t)
    await env.list_reply("opt_cooperative_society", "Cooperative society")
    await env.button(M.BTN_SKIP, "Skip")  # reg number
    await env.text("120")
    await env.text("Chairperson")
    await env.button(M.BTN_SKIP, "Skip")  # certificate
    await env.button(M.BTN_SKIP, "Skip")  # id
    await env.button(M.BTN_SKIP, "Skip")  # selfie
    assert await env.step() == "REVIEW"
    for body in env.graph.sent[:-1]:  # every message before the review
        ids = []
        if body.get("type") == "interactive":
            a = body["interactive"]["action"]
            ids = [b["reply"]["id"] for b in a["buttons"]] if "buttons" in a else [r["id"] for r in a["sections"][0]["rows"]]
        assert M.BTN_BACK not in ids and M.BTN_CANCEL not in ids
        text = (body.get("text") or {}).get("body") or body.get("interactive", {}).get("body", {}).get("text", "")
        assert "type *back*" not in text and "type *cancel*" not in text
    assert buttons(env) == [M.BTN_SUBMIT, M.BTN_EDIT, M.BTN_CANCEL]


async def test_address_must_have_five_characters(env):
    await env.register_until("type")
    for bad in ("Njo", "    ", "12345"):
        await env.text(bad)
        assert await env.step() == "ADDRESS"
    await env.text("  Kiamba,  Njoro ")
    assert (await env.answers())["address_text"] == "Kiamba, Njoro"
    assert await env.step() == "COLLECT_ID_DOCUMENT"


async def test_address_as_a_location_pin_with_and_without_a_place_name(env):
    await env.register_until("type")
    await env.location(lat=-0.3031, lon=36.08, name="Kiamba Village", address="Njoro, Nakuru")
    a = await env.answers()
    assert (a["address_text"], a["address_lat"], a["address_lng"]) == ("Kiamba Village, Njoro, Nakuru", -0.3031, 36.08)
    await env.button(M.BTN_SKIP, "Skip")
    await env.button(M.BTN_SKIP, "Skip")
    assert "Kiamba Village, Njoro, Nakuru (location pin shared)" in env.graph.texts()[-1]
    await env.button(M.BTN_SUBMIT, "Submit")
    f = await env.farmer()
    assert (f.address_text, f.address_lat, f.address_lng) == ("Kiamba Village, Njoro, Nakuru", -0.3031, 36.08)

    await env.register_until("type", wa_id="254712345678")
    await env.location(wa_id="254712345678", lat=-0.3, lon=36.1, name=None, address=None)  # current location only
    a = await env.answers("+254712345678")
    assert (a["address_text"], a["address_lat"], a["address_lng"]) == (None, -0.3, 36.1)
    assert await env.step("+254712345678") == "COLLECT_ID_DOCUMENT"


async def test_registration_wording_never_says_farm_for_the_address(env):
    await env.register_until("submit", skip_identity=True)
    texts = " ".join(env.graph.texts()).lower()
    assert "where do you farm" not in texts and "farm location" not in texts


async def test_identity_can_be_skipped(env):
    await env.register_until("submit", skip_identity=True)
    f = await env.farmer()
    assert f.status == "pending_review"
    assert (f.id_document_status, f.selfie_status) == ("DEFERRED", "DEFERRED")


# ------------------------------------------------------------------ validation and unexpected input
async def test_invalid_name_is_asked_again(env):
    await env.register_until("consent")
    for bad in ("1234", "a", "🌽🌽"):
        await env.text(bad)
        assert await env.step() == "NAME"
    await env.text("  Mary   Wanjiru ")
    assert await env.step() == "FARMER_TYPE"
    assert (await env.answers())["full_name"] == "Mary Wanjiru"


async def test_unexpected_message_type_re_asks_the_question(env):
    await env.register_until("name")
    await env.location()
    assert await env.step() == "FARMER_TYPE"
    await env.image()
    assert await env.step() == "FARMER_TYPE"
    await env.button("opt_nonsense", "?")
    assert await env.step() == "FARMER_TYPE"
    await env.text("individual")  # typed instead of tapped
    assert await env.step() == "ADDRESS"
    await env.image()  # a photo is not an address
    assert await env.step() == "ADDRESS"


async def test_skip_is_refused_on_required_steps(env):
    await env.register_until("name")
    await env.text("skip")
    assert await env.step() == "FARMER_TYPE" and M.CANT_SKIP in env.graph.texts()[-1]


# ------------------------------------------------------------------ back / cancel
async def test_typed_back_clears_the_previous_answer_and_asks_it_again(env):
    await env.register_until("address")
    await env.text("back")
    assert await env.step() == "ADDRESS"
    await env.text("back")
    assert await env.step() == "FARMER_TYPE"
    assert (await env.answers())["farmer_type"] is None
    await env.text("back")
    assert await env.step() == "NAME"


async def test_typed_menu_during_registration_explains_and_asks_again(env):
    await env.register_until("type")
    await env.text("menu")
    assert await env.step() == "ADDRESS" and M.MENU_NOT_YET in env.graph.texts()[-1]


async def test_cancel_at_review_asks_for_confirmation_no_goes_back_yes_deletes_everything(env):
    await env.register_until("selfie")
    f = await env.farmer()
    assert await env.step() == "REVIEW"
    await env.button(M.BTN_CANCEL, "Cancel")
    assert env.graph.texts()[-1] == "Cancel this registration? Your answers will be deleted."
    assert buttons(env) == [M.BTN_CANCEL_YES, M.BTN_CANCEL_NO]
    assert [b["reply"]["title"] for b in env.graph.last()["interactive"]["action"]["buttons"]] == ["Yes, cancel", "No, go back"]
    await env.button(M.BTN_CANCEL_NO, "No, go back")
    assert await env.step() == "REVIEW" and buttons(env) == [M.BTN_SUBMIT, M.BTN_EDIT, M.BTN_CANCEL]
    await env.button(M.BTN_CANCEL, "Cancel")
    await env.button(M.BTN_CANCEL_YES, "Yes, cancel")
    assert await env.farmer() is None
    assert "sending *Hi*" in env.graph.texts()[-1]
    assert env.graph.texts()[-1] == M.FARMER_CANCELLED
    from app.models import IdentityDocument
    assert await env.all(IdentityDocument, IdentityDocument.farmer_id == f.id) == []
    s = await env.sess()
    assert s.current_flow is None and s.farmer_id is None
    await env.text("Hi")  # starts again from consent
    assert buttons(env) == [M.BTN_CONSENT_YES, M.BTN_CONSENT_NO]


# ------------------------------------------------------------------ organization branch
async def test_cooperative_asks_org_details_with_filtered_legal_structures(env):
    await env.register_until("name")
    await env.list_reply("opt_cooperative", "Cooperative / FPO")
    for t in (env.ADDRESS, "Njoro Dairy Coop"):
        await env.text(t)
    assert await env.step() == "LEGAL_STRUCTURE"
    rows = buttons(env)
    assert "opt_producer_company" in rows and "opt_cooperative_society" in rows and "opt_shg" not in rows
    await env.list_reply("opt_cooperative_society", "Cooperative society")
    assert await env.step() == "REG_NUMBER"
    await env.button(M.BTN_SKIP, "Skip")
    await env.text("zero")
    assert await env.step() == "MEMBER_COUNT"
    await env.text("120")
    await env.text("Chairperson")
    assert await env.step() == "ORG_CERTIFICATE"
    env.graph.media["CERT1"] = ("application/pdf", b"%PDF-1.4 certificate")
    await env.document(media_id="CERT1")
    assert await env.step() == "COLLECT_ID_DOCUMENT"
    await env.button(M.BTN_SKIP, "Skip")
    await env.button(M.BTN_SKIP, "Skip")
    assert "Njoro Dairy Coop" in env.graph.texts()[-1]
    await env.button(M.BTN_SUBMIT, "Submit")
    f = await env.farmer()
    org = (await env.all(FarmerOrganization))[0]
    assert f.status == "pending_review" and f.farmer_type == "cooperative"
    assert (org.org_name, org.legal_structure, org.registration_number, org.member_count, org.applicant_role) == (
        "Njoro Dairy Coop", "cooperative_society", None, 120, "Chairperson")
    certs = await env.all(Media, Media.owner_id == f.id)
    assert len(certs) == 1 and certs[0].purpose == "org_certificate" and certs[0].mime_type == "application/pdf"


async def test_other_farmer_type_asks_for_a_description(env):
    await env.register_until("name")
    await env.list_reply("opt_other", "Other")
    assert await env.step() == "FARMER_TYPE_OTHER"
    await env.text("Beekeeper")
    assert await env.step() == "ADDRESS"
    assert (await env.answers())["farmer_type_other"] == "Beekeeper"


async def test_changing_type_to_individual_at_review_drops_org_details(env):
    await env.register_until("name")
    await env.list_reply("opt_group", "Farmer group")
    for t in (env.ADDRESS, "Upendo Group"):
        await env.text(t)
    await env.list_reply("opt_shg", "Self-help group (SHG)")
    await env.text("SHG/123")
    await env.text("15")
    await env.text("Secretary")
    await env.button(M.BTN_SKIP, "Skip")  # certificate
    await env.button(M.BTN_SKIP, "Skip")  # id
    await env.button(M.BTN_SKIP, "Skip")  # selfie
    assert await env.step() == "REVIEW"
    await env.button(M.BTN_EDIT, "Edit")
    await env.list_reply("edit_farmer_type", "Farmer type")
    await env.list_reply("opt_individual", "Individual farmer")
    assert await env.step() == "REVIEW"
    await env.button(M.BTN_SUBMIT, "Submit")
    assert (await env.farmer()).farmer_type == "individual"
    assert await env.all(FarmerOrganization) == []


async def test_edit_from_review_then_back_keeps_the_earlier_answer(env):
    await env.register_until("selfie")
    await env.button(M.BTN_EDIT, "Edit")
    await env.list_reply("edit_address", "Address")
    assert await env.step() == "ADDRESS"
    await env.text("back")
    assert await env.step() == "REVIEW"
    assert (await env.answers())["address_text"] == env.ADDRESS
    await env.button(M.BTN_EDIT, "Edit")
    await env.list_reply("edit_address", "Address")
    await env.text("Mau Narok, Njoro, Nakuru")
    assert await env.step() == "REVIEW" and "Mau Narok, Njoro, Nakuru" in env.graph.texts()[-1]
    await env.button(M.BTN_EDIT, "Edit")
    await env.list_reply("edit_name", "Name")
    await env.text("John K Kamau")
    assert await env.step() == "REVIEW" and "John K Kamau" in env.graph.texts()[-1]


# ------------------------------------------------------------------ resume
async def test_returning_after_a_pause_offers_continue_or_start_over(env):
    await env.register_until("type")

    async def age(s):
        sess = (await s.execute(ConversationSession.__table__.select())).first()
        await s.execute(ConversationSession.__table__.update().values(
            last_activity_at=utcnow() - timedelta(hours=env.c.settings.resume_greeting_after_hours + 1)))
        await s.commit()
        return sess

    await env.db(age)
    await env.text("Kiamba, Njoro")
    assert buttons(env) == [M.BTN_RESUME_CONTINUE, M.BTN_RESUME_RESTART]
    assert await env.step() == "ADDRESS"  # the answer was not taken
    await env.button(M.BTN_RESUME_CONTINUE, "Continue")
    assert await env.step() == "ADDRESS"
    await env.db(age)
    await env.text("hello")
    await env.button(M.BTN_RESUME_RESTART, "Start over")
    assert await env.step() == "NAME"
    assert (await env.farmer()).consent_given  # consent is kept


# ------------------------------------------------------------------ routing by status
async def _set_status(env, status, note=None, fields=None):
    async def go(s):
        await s.execute(Farmer.__table__.update().values(status=status, review_note=note,
                                                          review_requested_fields=fields))
        await s.commit()
    await env.db(go)


async def test_pending_review_is_told_it_is_under_review(env):
    await env.register_until("submit", skip_identity=True)
    await env.text("Hello?")
    assert env.graph.texts()[-1] == M.UNDER_REVIEW


async def test_pending_farmer_cannot_start_crop_registration(env):
    await env.register_until("submit", skip_identity=True)
    await env.button(M.BTN_MENU_REGISTER_CROP, "Register a crop")
    assert M.CROPS_BLOCKED in env.graph.texts()
    assert (await env.sess()).current_flow is None


async def test_needs_info_shows_note_and_updates_only_requested_fields(env):
    await env.register_until("submit", skip_identity=True)
    await _set_status(env, "needs_info", "Please give your full village name", ["address"])
    await env.text("Hi")
    assert "full village name" in env.graph.texts()[-1]
    assert M.BTN_FARMER_UPDATE in buttons(env)
    await env.button(M.BTN_FARMER_UPDATE, "Update details")
    assert await env.step() == "ADDRESS"
    await env.text("Mau Narok Centre, Njoro, Nakuru")
    assert await env.step() == "REVIEW"
    await env.button(M.BTN_EDIT, "Edit")
    assert set(buttons(env)) - {M.BTN_EDIT_DONE} == {"edit_address"}
    await env.list_reply(M.BTN_EDIT_DONE, "Back to summary")
    await env.button(M.BTN_SUBMIT, "Submit")
    f = await env.farmer()
    assert f.status == "pending_review" and f.address_text == "Mau Narok Centre, Njoro, Nakuru"
    assert f.full_name == "John Kamau"
    assert env.graph.texts()[-1] == M.FARMER_RESUBMITTED


async def test_rejected_shows_reason_and_can_reapply(env):
    await env.register_until("submit", skip_identity=True)
    await _set_status(env, "rejected", "We could not confirm you farm in Kenya")
    await env.text("Hi")
    assert "could not confirm" in env.graph.texts()[-1] and M.BTN_REAPPLY in buttons(env)
    await env.button(M.BTN_REAPPLY, "Re-apply")
    assert await env.step() == "REVIEW"
    await env.button(M.BTN_SUBMIT, "Submit")
    assert (await env.farmer()).status == "pending_review"


async def test_approved_farmer_gets_the_menu(env):
    await env.approved_farmer()
    await env.text("Hi")
    assert {M.BTN_MENU_REGISTER_CROP, M.BTN_MENU_MY_CROPS, M.BTN_MENU_HELP} <= set(buttons(env))


async def test_submit_keeps_the_identity_documents_and_records_statuses(env):
    from app.models import IdentityDocument
    await env.register_until("submit")
    f = await env.farmer()
    assert f.wa_id == E164
    assert (f.id_document_status, f.selfie_status) == ("RECEIVED", "RECEIVED")
    kinds = sorted(d.kind for d in await env.all(IdentityDocument, IdentityDocument.farmer_id == f.id))
    assert kinds == ["ID_FRONT", "SELFIE"]
