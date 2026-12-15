"""Zambia, the pilot country: +260 numbers get Zambian examples, organisation options, ID types (NRC, passport,
driving licence), the 50 kg bag button; NRC numbers typed in messages are hidden. Kenya and the fallback unchanged."""
from __future__ import annotations

from datetime import date

from app.models import Farmer
from app.schemas.conversation import CropDraft, Draft
from app.services.conversation_service import stamp_country
from app.workflows import farmer_flow, identity_flow
from app.workflows import messages as M
from app.workflows.phone_country import country_from_phone
from app.workflows.redaction import redact_id_numbers
from app.workflows.validators import ValidationFailure, add_months, month_start, validate_address

ZM = "260971234567"  # WhatsApp sends the number without +
KE = "254712345678"


def last_text(env) -> str:
    return env.graph.texts()[-1]


def test_plus_260_is_zambia_and_drafts_get_its_settings():
    assert country_from_phone("+260971234567") == country_from_phone(ZM) == "ZM"
    d, c = Draft(), CropDraft()
    stamp_country(d, ZM)
    stamp_country(c, ZM)
    assert (d.country, d.id_country, c.country) == ("ZM", "ZM", "ZM")
    # wording: the farmer fallback (KE) for countries without farmer settings; the ID: always the number's own country
    for wa_id, wording, ids in ((KE, "KE", "KE"), ("26771234567", "KE", "BW"), ("15551234567", "KE", "US")):
        d = Draft()
        stamp_country(d, wa_id)
        assert (d.country, d.id_country) == (wording, ids)


def test_zambian_texts_and_options():
    d = Draft(country="ZM", id_country="ZM")
    assert M.address_question("ZM") == ("What is your address? Please type your village/town, area and district. "
                                        "For example: _Chongwe, Lusaka Province_")
    assert M.ADDRESS_QUESTION == M.address_question("KE") and "Kiamba Village, Njoro, Nakuru" in M.ADDRESS_QUESTION
    try:
        validate_address("ab", "ZM")
    except ValidationFailure as e:
        assert "area and district" in e.message and "Chongwe, Lusaka Province" in e.message
    assert ("cooperative", "Cooperative", None) in farmer_flow.type_options(d)
    assert ("cooperative", "Cooperative / FPO", "Agricultural cooperative / FPO") in farmer_flow.type_options(Draft())
    for ftype in ("group", "cooperative", "commercial"):  # one Zambian list for every organisation type
        d.farmer_type = ftype
        assert [c for c, _, _ in farmer_flow.legal_options(d)] == [
            "cooperative_society", "registered_company", "farmer_group", "other"]
    d.farmer_type = "individual"
    assert farmer_flow.legal_options(d) == []
    ke = Draft(country="KE", farmer_type="cooperative")
    assert "producer_company" in [c for c, _, _ in farmer_flow.legal_options(ke)]
    assert [t.code for t in identity_flow.id_types("ZM")] == ["ZAMBIA_NRC", "PASSPORT", "DRIVING_LICENCE"]
    assert [t.code for t in identity_flow.id_types("KE")] == ["KENYA_ID"]


def test_nrc_numbers_are_hidden_but_dates_and_fractions_are_not():
    for text in ("123456/78/1", "My NRC is 123456 / 78 / 1.", "nrc: 123456/78/1 thanks"):
        out, hidden = redact_id_numbers(text)
        assert hidden and "123456" not in out and "/78/1" not in out
    for text in ("Planted on 12/03/2026", "1/2 acre", "20 bags of 50 kg"):
        assert redact_id_numbers(text) == (text, False)


async def test_a_zambian_farmer_registers_with_zambian_examples_and_options(env):
    await env.text("Hi", wa_id=ZM)
    await env.button("consent_yes", "Yes", wa_id=ZM)
    await env.text("Mwila Banda", wa_id=ZM)
    await env.list_reply("opt_cooperative", "Cooperative", wa_id=ZM)
    assert last_text(env) == M.address_question("ZM")
    await env.text("Chongwe, Lusaka Province", wa_id=ZM)
    await env.text("Chongwe Farmers Cooperative", wa_id=ZM)
    assert env.graph.last_buttons()[:4] == ["opt_cooperative_society", "opt_registered_company", "opt_farmer_group",
                                            "opt_other"]
    await env.list_reply("opt_cooperative_society", "Cooperative society", wa_id=ZM)
    assert "the PACRA or cooperative registration number of your cooperative" in last_text(env)
    await env.text("COOP 4521", wa_id=ZM)
    await env.text("120", wa_id=ZM)
    await env.text("Chairperson", wa_id=ZM)
    await env.button("nav_skip", "Skip", wa_id=ZM)  # certificate
    assert last_text(env) == M.id_text("id.choose")
    assert env.graph.last_buttons()[:3] == ["idtype_ZAMBIA_NRC", "idtype_PASSPORT", "idtype_DRIVING_LICENCE"]
    await env.list_reply("idtype_ZAMBIA_NRC", "NRC", wa_id=ZM)
    assert "front* of your National Registration Card (NRC)." in last_text(env)
    f = await env.farmer("+260971234567")
    assert f.country == "ZM"


async def test_a_zambian_crop_offers_the_50_kg_bag(env):
    await env.approved_farmer(wa_id=ZM)
    today = month_start(date.today())
    planting, harvest = add_months(today, -1).strftime("%Y-%m"), add_months(today, 3).strftime("%Y-%m")
    await env.button("menu_register_crop", "Register a crop", wa_id=ZM)
    await env.text("Maize", wa_id=ZM)
    await env.button("nav_skip", "Skip", wa_id=ZM)  # field location
    await env.text("2", wa_id=ZM)
    await env.button("opt_acre", "Acres", wa_id=ZM)
    await env.text("SC 403", wa_id=ZM)
    await env.list_reply(f"month_{planting}", planting, wa_id=ZM)
    await env.list_reply(f"month_{harvest}", harvest, wa_id=ZM)
    await env.text("40", wa_id=ZM)
    await env.button("opt_bag", "Bags", wa_id=ZM)
    assert last_text(env).startswith("How many kg does one bag hold? For example *50*.")
    assert env.graph.last_buttons() == ["opt_50"]
    await env.button("opt_50", "50 kg", wa_id=ZM)
    s = await env.sess("+260971234567")
    assert s.answers["kg_per_bag"] == 50 and s.answers["country"] == "ZM"


async def test_kenya_keeps_its_examples_and_the_typed_bag_size(env):
    await env.text("Hi", wa_id=KE)
    await env.button("consent_yes", "Yes", wa_id=KE)
    await env.text("John Kamau", wa_id=KE)
    await env.list_reply("opt_individual", "Individual farmer", wa_id=KE)
    assert last_text(env) == M.ADDRESS_QUESTION
    f: Farmer = await env.farmer("+254712345678")
    assert f.country == "KE"
