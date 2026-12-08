"""Crop Registration (approved farmers only), My crops (edit, delete), Ops review of crops, notifications and the
shared buyer-visibility rule."""
from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import select

from app.models import CropRegistrationHistory, Farmer, Media, Message, ReviewActionLog
from app.services import crop_service
from app.workflows import messages as M
from app.workflows.validators import add_months, month_start
from tests.conftest import WA_ID, make_image


def buttons(env) -> list[str]:
    return env.graph.last_buttons()


def month(offset: int) -> str:
    return add_months(month_start(date.today()), offset).strftime("%Y-%m")


# ------------------------------------------------------------------ server-side block
async def test_crop_registration_is_blocked_unless_the_farmer_is_approved(env):
    await env.register_until("submit", skip_identity=True)  # pending_review
    await env.button(M.BTN_MENU_REGISTER_CROP, "Register a crop")
    await env.button(M.BTN_MENU_MY_CROPS, "My crops")
    await env.button(f"{M.CROP_EDIT_PREFIX}00000000-0000-0000-0000-000000000000", "Edit")
    assert env.graph.texts().count(M.CROPS_BLOCKED) == 3
    assert (await env.sess()).current_flow is None


async def test_service_refuses_a_crop_for_a_farmer_who_is_not_approved(env):
    await env.register_until("submit", skip_identity=True)
    from app.schemas.conversation import CropDraft

    async def go(s):
        f = (await s.execute(select(Farmer))).scalar_one()
        with pytest.raises(PermissionError):
            await crop_service.submit_new(s, f, CropDraft())
    await env.db(go)


async def test_open_crop_flow_is_dropped_when_the_farmer_is_no_longer_approved(env):
    f = await env.approved_farmer()
    await env.crop_until("area")

    async def demote(s):
        await s.execute(Farmer.__table__.update().values(status="needs_info", review_requested_fields=["name"]))
        await s.commit()
    await env.db(demote)
    await env.text("acres")
    s = await env.sess()
    assert s.current_flow is None and f.id
    assert "Update details" in str(env.graph.last())


# ------------------------------------------------------------------ happy path
async def test_crop_happy_path_stores_units_history_and_photos(env):
    await env.approved_farmer()
    await env.crop_until("photo2", planting=month(-1), harvest=month(3))
    review = env.graph.texts()[-1]
    assert "Maize" in review and "2 acres" in review.lower()
    await env.button(M.BTN_SUBMIT, "Submit")
    (crop,) = await env.crops()
    assert crop.crop_id == "maize" and crop.status == "pending_review" and crop.version == 1
    assert crop.area_unit == "acre" and crop.area_hectares == pytest.approx(2 * 0.40468564224)
    assert crop.expected_qty_unit == "bag" and crop.kg_per_bag == 90 and crop.expected_qty_kg == 1800
    assert crop.sale_qty_value == 10 and crop.sale_qty_kg == 900
    assert crop.planting_month.isoformat()[:7] == month(-1)
    assert crop.expected_harvest_month.isoformat()[:7] == month(3)
    assert crop.variety_other_text == "H614" and crop.latitude == pytest.approx(-1.2921)
    photos = await env.all(Media, Media.owner_id == crop.id, Media.deleted_at.is_(None))
    assert len(photos) == 2 and {p.purpose for p in photos} == {"crop_photo"} and {p.owner_type for p in photos} == {"crop"}
    hist = await env.all(CropRegistrationHistory, CropRegistrationHistory.crop_registration_id == crop.id)
    assert [(h.version, h.change_type) for h in hist] == [(1, "submit")]
    assert "Maize" in env.graph.texts()[-1]
    assert M.BTN_MENU_REGISTER_CROP in buttons(env)  # back to the menu, offering another
    assert (await env.sess()).current_flow is None


async def test_typo_in_crop_name_offers_matches(env):
    await env.approved_farmer()
    await env.button(M.BTN_MENU_REGISTER_CROP, "Register a crop")
    await env.text("tomatoe")
    assert await env.step() in ("FARM_LOCATION", "CROP_PICK")
    if await env.step() == "CROP_PICK":
        assert "crop_tomato" in buttons(env)
        await env.button("crop_tomato", "Tomato")
    assert (await env.answers())["crop_id"] == "tomato"


async def test_unknown_crop_is_asked_again(env):
    await env.approved_farmer()
    await env.button(M.BTN_MENU_REGISTER_CROP, "Register a crop")
    await env.text("xqzzv")
    assert await env.step() == "CROP_NAME" and M.NO_CROP_MATCH in env.graph.texts()[-1]


async def test_location_and_variety_are_optional(env):
    await env.approved_farmer()
    await env.crop_until("crop")
    await env.button(M.BTN_SKIP, "Skip")
    await env.text("1.5 hectares")  # value and unit together
    assert await env.step() == "VARIETY"
    await env.button(M.BTN_VARIETY_UNKNOWN, "Don't know")
    assert await env.step() == "PLANTING_MONTH"
    a = await env.answers()
    assert a["location_skipped"] and a["variety_unknown"] and a["area_unit"] == "hectare"


async def test_area_must_be_positive(env):
    await env.approved_farmer()
    await env.crop_until("location")
    for bad in ("0", "-2", "abc"):
        await env.text(bad)
        assert await env.step() == "AREA_VALUE"


async def test_planting_more_than_12_months_ahead_is_refused(env):
    await env.approved_farmer()
    await env.crop_until("variety")
    await env.text(add_months(month_start(date.today()), 13).strftime("%b %Y"))
    assert await env.step() == "PLANTING_MONTH"


async def test_planting_long_ago_warns_and_needs_confirmation(env):
    await env.approved_farmer()
    await env.crop_until("variety")
    await env.text(add_months(month_start(date.today()), -30).strftime("%b %Y"))
    assert await env.step() == "PLANTING_MONTH" and buttons(env)[:2] == [M.BTN_YES, M.BTN_NO]
    await env.button(M.BTN_YES, "Yes")
    assert await env.step() == "HARVEST_MONTH"


async def test_harvest_before_planting_is_refused(env):
    await env.approved_farmer()
    await env.crop_until("planting", planting=month(2))
    await env.text(add_months(month_start(date.today()), 1).strftime("%b %Y"))
    assert await env.step() == "HARVEST_MONTH"


async def test_sale_quantity_cannot_exceed_expected(env):
    await env.approved_farmer()
    await env.crop_until("kg_per_bag")
    await env.text("25")
    assert await env.step() == "SALE_QTY"
    await env.text("all")
    assert (await env.answers())["sale_value"] == 20


async def test_tonnes_are_converted_to_kg(env):
    await env.approved_farmer()
    await env.crop_until("harvest")
    await env.text("3 tonnes")
    assert await env.step() == "SALE_QTY"
    await env.text("2")
    await env.identity_image()
    await env.identity_image()
    await env.button(M.BTN_SUBMIT, "Submit")
    (crop,) = await env.crops()
    assert (crop.expected_qty_kg, crop.sale_qty_kg, crop.kg_per_bag) == (3000, 2000, None)


async def test_exactly_two_photos_pdf_refused_image_document_accepted(env):
    await env.approved_farmer()
    await env.crop_until("sale")
    await env.document(mime="application/pdf")  # not an image: refused, asked again
    assert await env.step() == "CROP_PHOTOS" and "I can only accept a photo" in env.graph.texts()[-1]
    await env.identity_image()
    assert await env.step() == "CROP_PHOTOS" and "1 of 2" in env.graph.texts()[-1]
    await env.document(mime="application/octet-stream", data=make_image((1200, 900), "JPEG"))  # a .JPG sent as a file
    assert await env.step() == "CROP_REVIEW"
    assert {m.mime_type for m in await env.all(Media, Media.purpose == "crop_photo")} == {"image/jpeg"}


async def test_cancel_crop_registration_removes_uploaded_photos(env):
    await env.approved_farmer()
    await env.crop_until("photo1")
    await env.button(M.BTN_CANCEL, "Cancel")
    await env.button(M.BTN_CANCEL_YES, "Yes")
    assert await env.crops() == []
    assert await env.all(Media, Media.purpose == "crop_photo") == []
    assert M.CROP_CANCELLED in env.graph.texts()[-1]


async def test_back_in_the_crop_flow(env):
    await env.approved_farmer()
    await env.crop_until("unit")
    await env.button(M.BTN_BACK, "Back")
    assert await env.step() == "AREA_UNIT"
    await env.text("back")
    assert await env.step() == "AREA_VALUE"


# ------------------------------------------------------------------ My crops: view, edit, delete
async def test_my_crops_lists_area_harvest_and_status(env):
    await env.approved_farmer()
    crop = await env.register_crop()
    await env.button(M.BTN_MENU_MY_CROPS, "My crops")
    rows = env.graph.last()["interactive"]["action"]["sections"][0]["rows"]
    assert rows[0]["id"] == f"{M.CROP_VIEW_PREFIX}{crop.id}" and rows[0]["title"] == "Maize"
    assert "ha" in rows[0]["description"] and "review" in rows[0]["description"].lower()


async def test_edit_area_goes_back_to_review_with_version_and_history(env):
    await env.approved_farmer()
    crop = await env.register_crop()
    await env.admin("POST", f"/crops/{crop.id}/review", json={"action": "approve"})
    await env.button(f"{M.CROP_EDIT_PREFIX}{crop.id}", "Edit")
    await env.list_reply("edit_area", "Area")
    assert await env.step() == "AREA_VALUE"
    await env.text("0")
    assert await env.step() == "AREA_VALUE"  # same validation as registration
    await env.text("3")
    await env.button("opt_hectare", "Hectares")
    assert await env.step() == "CROP_REVIEW"
    await env.button(M.BTN_SUBMIT, "Submit")
    (c,) = await env.crops()
    assert (c.area_value, c.area_unit, c.area_hectares) == (3, "hectare", 3)
    assert c.status == "pending_review" and c.version == 2
    hist = await env.all(CropRegistrationHistory, CropRegistrationHistory.crop_registration_id == c.id)
    assert sorted((h.version, h.change_type) for h in hist) == [(1, "submit"), (2, "edit")]


async def test_replacing_photos_soft_deletes_both_old_ones(env):
    await env.approved_farmer()
    crop = await env.register_crop()
    old = {m.id for m in await env.all(Media, Media.owner_id == crop.id)}
    await env.button(f"{M.CROP_EDIT_PREFIX}{crop.id}", "Edit")
    await env.list_reply("edit_photos", "Photos")
    await env.identity_image()
    await env.identity_image()
    await env.button(M.BTN_SUBMIT, "Submit")
    rows = await env.all(Media, Media.owner_id == crop.id)
    live = {m.id for m in rows if m.deleted_at is None}
    gone = {m.id for m in rows if m.deleted_at is not None}
    assert gone == old and len(live) == 2 and not (live & old)


async def test_cancelled_edit_keeps_the_crop_unchanged(env):
    await env.approved_farmer()
    crop = await env.register_crop()
    await env.button(f"{M.CROP_EDIT_PREFIX}{crop.id}", "Edit")
    await env.list_reply("edit_photos", "Photos")
    await env.identity_image()
    await env.text("cancel")
    await env.button(M.BTN_CANCEL_YES, "Yes")
    (c,) = await env.crops()
    assert c.version == 1
    assert len(await env.all(Media, Media.owner_id == crop.id, Media.deleted_at.is_(None))) == 2
    assert len(await env.all(Media, Media.purpose == "crop_photo")) == 2  # the extra upload was removed


async def test_delete_is_confirmed_then_soft_deleted_with_history(env):
    await env.approved_farmer()
    crop = await env.register_crop()
    await env.button(f"{M.CROP_DELETE_PREFIX}{crop.id}", "Delete")
    assert buttons(env)[0] == f"{M.CROP_DELETE_YES_PREFIX}{crop.id}"
    await env.button(M.BTN_CROP_DELETE_NO, "No")
    assert (await env.crops())[0].deleted_at is None
    await env.button(f"{M.CROP_DELETE_YES_PREFIX}{crop.id}", "Yes, delete")
    (c,) = await env.crops()
    assert c.deleted_at is not None
    assert all(m.deleted_at is not None for m in await env.all(Media, Media.owner_id == crop.id))
    hist = await env.all(CropRegistrationHistory, CropRegistrationHistory.crop_registration_id == c.id)
    assert "delete" in {h.change_type for h in hist}
    await env.button(M.BTN_MENU_MY_CROPS, "My crops")
    assert M.NO_CROPS in env.graph.texts()[-1]


async def test_a_farmer_cannot_touch_another_farmers_crop(env):
    await env.approved_farmer()
    crop = await env.register_crop()
    other = "254711111111"
    await env.approved_farmer(wa_id=other)
    await env.button(f"{M.CROP_DELETE_YES_PREFIX}{crop.id}", "Yes", wa_id=other)
    await env.button(f"{M.CROP_EDIT_PREFIX}{crop.id}", "Edit", wa_id=other)
    assert (await env.crops())[0].deleted_at is None
    assert (await env.sess("+" + other)).current_flow is None


async def test_locked_crop_cannot_be_edited_or_deleted(env, monkeypatch):
    await env.approved_farmer()
    crop = await env.register_crop()

    async def locked(session, c):
        return True
    monkeypatch.setattr(crop_service, "is_locked", locked)
    await env.button(f"{M.CROP_EDIT_PREFIX}{crop.id}", "Edit")
    assert M.CROP_LOCKED in env.graph.texts()[-1]
    await env.button(f"{M.CROP_DELETE_YES_PREFIX}{crop.id}", "Yes")
    assert M.CROP_LOCKED in env.graph.texts()[-1]
    assert (await env.crops())[0].deleted_at is None


# ------------------------------------------------------------------ Ops review and notifications
async def test_farmer_approval_notification_offers_crop_registration(env):
    await env.approved_farmer()
    last = env.graph.last()
    assert last["type"] == "interactive" and M.BTN_MENU_REGISTER_CROP in buttons(env)
    acts = await env.all(ReviewActionLog)
    assert [(a.entity_type, a.action, a.ops_user_id) for a in acts] == [("farmer", "approve", "ops@test")]


async def test_farmer_review_requires_pending_review_and_valid_input(env):
    await env.register_until("consent")
    f = await env.farmer()
    r = await env.admin("POST", f"/farmers/{f.id}/review", json={"action": "approve"})
    assert r.status_code == 409  # still in progress
    await env.register_until("submit", skip_identity=True, wa_id="254722222222")
    g = await env.farmer("+254722222222")
    assert (await env.admin("POST", f"/farmers/{g.id}/review", json={"action": "reject"})).status_code == 422
    assert (await env.admin("POST", f"/farmers/{g.id}/review",
                            json={"action": "request_info", "fields": ["shoe_size"]})).status_code == 422
    r = await env.admin("POST", f"/farmers/{g.id}/review", json={"action": "request_info", "fields": ["address"],
                                                                 "note": "Which village?"})
    assert r.status_code == 200 and (await env.farmer("+254722222222")).status == "needs_info"


async def test_crop_decisions_notify_with_the_crop_name(env):
    await env.approved_farmer()
    crop = await env.register_crop()
    r = await env.admin("POST", f"/crops/{crop.id}/review", json={"action": "reject", "note": "Photos are blurry"})
    assert r.status_code == 200
    assert "Maize" in env.graph.texts()[-1] and "blurry" in env.graph.texts()[-1]
    assert (await env.crops())[0].status == "rejected"


async def test_crop_needs_info_quick_reply_opens_the_crop_for_editing(env, settings):
    await env.approved_farmer()
    crop = await env.register_crop()

    async def close_window(s):  # outside the 24h window: the template is used
        from app.models import ConversationSession
        await s.execute(ConversationSession.__table__.update().values(last_inbound_at=None))
        await s.commit()
    await env.db(close_window)
    r = await env.admin("POST", f"/crops/{crop.id}/review",
                        json={"action": "request_info", "fields": ["photos"], "note": "Please send clearer photos"})
    assert r.status_code == 200
    tpl = env.graph.last()
    assert tpl["type"] == "template" and tpl["template"]["name"] == "crop_needs_info"
    comps = tpl["template"]["components"]
    assert any(c.get("type") == "button" and c["parameters"][0]["payload"] == f"{M.CROP_EDIT_PREFIX}{crop.id}"
               for c in comps)
    await env.quick_reply(f"{M.CROP_EDIT_PREFIX}{crop.id}", "Edit crop")
    assert await env.step() == "CROP_PHOTOS"  # only the requested field is asked
    await env.identity_image()
    await env.identity_image()
    assert await env.step() == "CROP_REVIEW"
    await env.button(M.BTN_SUBMIT, "Submit")
    (c,) = await env.crops()
    assert c.status == "pending_review" and c.version == 2


async def test_crop_cannot_be_approved_for_a_farmer_who_is_not_approved(env):
    await env.approved_farmer()
    crop = await env.register_crop()

    async def demote(s):
        await s.execute(Farmer.__table__.update().values(status="needs_info"))
        await s.commit()
    await env.db(demote)
    r = await env.admin("POST", f"/crops/{crop.id}/review", json={"action": "approve"})
    assert r.status_code == 409


async def test_opted_out_farmer_is_not_notified(env):
    await env.register_until("submit", skip_identity=True)
    await env.text("STOP")
    f = await env.farmer()
    n = len(env.graph.sent)
    r = await env.admin("POST", f"/farmers/{f.id}/review", json={"action": "approve"})
    assert r.json()["notification"].startswith("not_sent") and len(env.graph.sent) == n


# ------------------------------------------------------------------ buyer visibility (one shared rule)
async def test_buyer_visibility_only_approved_crops_of_approved_farmers_not_deleted(env):
    await env.approved_farmer()
    a = await env.register_crop()
    b = await env.register_crop()
    c = await env.register_crop()
    for crop in (a, b, c):
        await env.admin("POST", f"/crops/{crop.id}/review", json={"action": "approve"})
    await env.register_crop()  # pending: not visible
    await env.button(f"{M.CROP_DELETE_YES_PREFIX}{b.id}", "Yes")  # deleted: not visible

    async def visible(s):
        return {r.id for r in (await s.execute(crop_service.buyer_visible_crops())).scalars()}
    assert await env.db(visible) == {a.id, c.id}
    r = await env.admin("GET", "/crops", params={"visible_to_buyers": "true"})
    assert {i["id"] for i in r.json()["items"]} == {str(a.id), str(c.id)}

    async def demote(s):
        await s.execute(Farmer.__table__.update().values(status="needs_info"))
        await s.commit()
    await env.db(demote)
    assert await env.db(visible) == set()  # the farmer is no longer approved


async def test_admin_crop_detail_has_history_and_photos(env):
    await env.approved_farmer()
    crop = await env.register_crop()
    r = await env.admin("GET", f"/crops/{crop.id}")
    body = r.json()
    assert r.status_code == 200 and len(body["photos"]) == 2 and body["history"][0]["change_type"] == "submit"
    f = await env.farmer()
    r = await env.admin("GET", f"/farmers/{f.id}")
    assert r.status_code == 200 and r.json()["crops"][0]["crop_name"] == "Maize"


# ------------------------------------------------------------------ reliability
async def test_duplicate_webhook_creates_one_crop(env):
    await env.approved_farmer()
    await env.crop_until("photo2")
    p = env.fixture("interactive_button")
    env._msg(p)["interactive"]["button_reply"] = {"id": M.BTN_SUBMIT, "title": "Submit"}
    await env.post(p)
    await env.post(p)  # Meta retries with the same message id
    assert len(await env.crops()) == 1
    assert len(await env.all(Message, Message.wa_message_id == env._msg(p)["id"])) == 1


async def test_menu_free_text_goes_to_claude_and_the_reply_is_guarded(env):
    from app.enums import Intent
    from tests.conftest import make_ai
    await env.approved_farmer()
    env.claude.push(make_ai(Intent.REGISTER_CROP))
    await env.text("I want to add my beans")
    assert (await env.sess()).current_flow == "crop_registration"
    await env.text("cancel")
    await env.button(M.BTN_CANCEL_YES, "Yes")
    env.claude.push(make_ai(Intent.GENERAL_QUESTION, text="Prices are set by buyers on Ezina."))
    await env.text("how are prices set?")
    assert "Prices are set by buyers" in env.graph.texts()[-1]
    assert WA_ID not in str(env.claude.contexts[-1].facts)


async def test_crop_questions_have_no_back_or_cancel_buttons_only_the_review_does(env):
    await env.approved_farmer()
    n = len(env.graph.sent)
    await env.crop_until("photo2")
    for body in env.graph.sent[n:-1]:
        if body.get("type") == "interactive":
            a = body["interactive"]["action"]
            ids = [b["reply"]["id"] for b in a["buttons"]] if "buttons" in a else [r["id"] for r in a["sections"][0]["rows"]]
            assert M.BTN_BACK not in ids and M.BTN_CANCEL not in ids, ids
    assert await env.step() == "CROP_REVIEW"
    assert env.graph.last_buttons() == [M.BTN_SUBMIT, M.BTN_EDIT, M.BTN_CANCEL]
    await env.button(M.BTN_CANCEL, "Cancel")
    assert env.graph.texts()[-1] == "Cancel this crop registration? Your answers will be deleted."
    await env.button(M.BTN_CANCEL_NO, "No, go back")
    assert await env.step() == "CROP_REVIEW"


async def test_typed_menu_or_back_in_the_crop_flow_still_work(env):
    await env.approved_farmer()
    await env.crop_until("area")
    await env.text("back")
    assert await env.step() == "AREA_VALUE"
    await env.text("menu")  # leaving loses the answers: confirm first
    assert env.graph.last_buttons() == [M.BTN_CANCEL_YES, M.BTN_CANCEL_NO]
    await env.button(M.BTN_CANCEL_YES, "Yes, cancel")
    assert (await env.sess()).current_flow is None and M.BTN_MENU_REGISTER_CROP in env.graph.last_buttons()


async def test_two_photos_sent_together_get_one_reply_the_summary(env):
    await env.approved_farmer()
    await env.crop_until("sale")
    p = env.fixture("image")
    first = env._msg(p)
    first["image"]["id"] = env.add_media(size=(1200, 900))
    second = {**first, "id": "wamid.SECOND", "timestamp": str(int(first["timestamp"]) + 1),
              "image": {**first["image"], "id": env.add_media(size=(1200, 900))}}
    p["entry"][0]["changes"][0]["value"]["messages"].append(second)  # WhatsApp: both picked at once
    n = len(env.graph.sent)
    await env.post(p)
    replies = env.graph.texts()[-(len(env.graph.sent) - n):] if len(env.graph.sent) > n else []
    assert await env.step() == "CROP_REVIEW"
    assert not any("Please send" in r or "1 of 2" in r for r in replies)  # no request for photos already sent
    assert "*Photos:* 2 received" in env.graph.texts()[-1]


async def test_one_photo_then_a_short_request_for_the_other(env):
    await env.approved_farmer()
    await env.crop_until("photo1")
    assert env.graph.texts()[-1] == "Photo 1 of 2 received 📷. Please send 1 more photo of the Maize."
