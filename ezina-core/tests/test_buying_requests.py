"""Buyer buying requests: validation and units, permissions, status changes, optimistic locking, renew, Ops review,
the expiry job (time zones), the matching query, and the email outbox."""
from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select, update

from app.buying import rules, service
from app.buying.models import BuyingRequest, BuyingRequestHistory, Country, Grade, NotificationEvent
from app.buying.queries import active_buying_requests
from app.database import utcnow
from app.models import Buyer, User
from app.notify.dispatcher import process_due
from ezina_domain.models import Crop, CropVariety, ReviewActionLog

NAIROBI = ZoneInfo("Africa/Nairobi")
B = "/api/buyer/buying-requests"
A = "/api/admin/buying-requests"


def today() -> date:
    return datetime.now(NAIROBI).date()


def body(**over) -> dict:
    """A complete, valid one-time request (dates in the future)."""
    d = {
        "crop_id": "maize", "variety_any": True, "grade_code": "grade_a",
        "quality_spec_text": "moisture <= 14%, no rot",
        "qty_min": "1", "qty_max": "2", "qty_unit": "tonne",
        "price_min": "9.80", "price_max": "10.50", "price_unit": "kg",
        "frequency": "one_time", "delivery_date_from": str(today() + timedelta(days=10)),
        "locations": ["Nakuru", "Eldoret"], "fulfilment_mode": "buyer_collects", "collection_notes": "Gate 2",
        "packaging_text": "50 kg bags", "payment_terms": "within_7_days", "payment_methods": ["mobile_money"],
    }
    d.update(over)
    return {k: v for k, v in d.items() if v is not ...}


async def seed(env) -> None:
    async with env.c.db.sessionmaker() as s, s.begin():
        s.add_all([
            Crop(id="maize", names_by_locale={"en": "Maize"}, aliases=[], active=True),
            Crop(id="teff", names_by_locale={"en": "Teff"}, aliases=[], active=False),
            Crop(id="beans", names_by_locale={"en": "Beans"}, aliases=[], active=True),
        ])
        await s.flush()
        s.add_all([
            CropVariety(id="maize_h614", crop_id="maize", name="H614", aliases=[]),
            CropVariety(id="beans_rosecoco", crop_id="beans", name="Rosecoco", aliases=[]),
            Country(code="KE", name="Kenya", currency="KES", currency_symbol="KSh", timezone="Africa/Nairobi"),
            Country(code="IN", name="India", currency="INR", currency_symbol="₹", timezone="Asia/Kolkata"),
            Country(code="BW", name="Botswana", currency="BWP", currency_symbol="P", timezone="Africa/Gaborone"),
            Grade(code="any", label="Any", sort_order=0), Grade(code="grade_a", label="Grade A", sort_order=1),
            Grade(code="other", label="Other", requires_text=True, sort_order=9),
        ])


async def buyer(env, email="amina@agro.co.ke", status="verified", country="KE", phone="+254712345678") -> uuid.UUID:
    """A signed-in buyer with the given status (the client is signed in as this buyer afterwards)."""
    me = await env.verified_buyer(email=email)
    uid = uuid.UUID(me["id"]) if "id" in me else None
    async with env.c.db.sessionmaker() as s, s.begin():
        u = (await s.execute(select(User).where(User.email == email))).scalar_one()
        uid = u.id
        b = await s.get(Buyer, uid) or Buyer(user_id=uid)
        b.status, b.phone, b.country, b.business_address, b.company_name = (
            status, phone, country, "Plot 4, Industrial Area, Nairobi", "Agro Ltd")
        s.add(b)
    return uid


async def as_user(env, email):
    env.client.cookies.clear()
    r = await env.signin(email)
    assert r.status_code == 200, r.text


@pytest.fixture
async def ready(env):
    await seed(env)
    await buyer(env)
    return env


async def create(env, **over):
    r = await env.client.post(B, json={**body(**over), "submit": True})
    assert r.status_code == 201, r.text
    return r.json()


async def approve(env, rid, version, buyer_email="amina@agro.co.ke"):
    await env.staff()
    r = await env.client.post(f"{A}/{rid}/review", json={"action": "approve", "expected_version": version})
    assert r.status_code == 200, r.text
    await as_user(env, buyer_email)
    return r.json()


async def events(env, request_id=None) -> list[NotificationEvent]:
    async with env.c.db.sessionmaker() as s:
        stmt = select(NotificationEvent).order_by(NotificationEvent.created_at)
        if request_id:
            stmt = stmt.where(NotificationEvent.entity_id == uuid.UUID(request_id))
        return list((await s.execute(stmt)).scalars())


# ================================================================== rules (no database)
def F(**kw) -> rules.Fields:
    base = dict(crop_id="maize", variety_any=True, grade_code="any", qty_min=Decimal(1), qty_max=Decimal(2),
                qty_unit="kg", price_min=Decimal(10), price_max=Decimal(12), price_unit="kg", frequency="one_time",
                delivery_date_from=today() + timedelta(days=3), locations=["Nakuru"],
                fulfilment_mode="buyer_collects", payment_terms="on_delivery", payment_methods=["cash"])
    base.update(kw)
    return rules.Fields(**base)


def check(**kw) -> rules.Fields:
    return rules.validate(F(**kw), complete=True, tz="Africa/Nairobi")


def err(**kw) -> str:
    with pytest.raises(rules.RuleError) as e:
        check(**kw)
    return e.value.field


def test_units_are_normalised_to_kg_and_price_per_kg():
    n = rules.normalise(check(qty_min=Decimal(20), qty_max=Decimal(40), qty_unit="bag", kg_per_pack=Decimal(90),
                              price_min=Decimal(4500), price_max=Decimal(5400), price_unit="bag"))
    assert (n.min_qty_kg, n.max_qty_kg) == (Decimal("1800.000"), Decimal("3600.000"))
    assert (n.price_min_per_kg, n.price_max_per_kg) == (Decimal("50.0000"), Decimal("60.0000"))
    n = rules.normalise(check(qty_min=Decimal("1.5"), qty_max=Decimal(3), qty_unit="tonne",
                              price_min=Decimal(9800), price_max=Decimal(10500), price_unit="tonne"))
    assert (n.min_qty_kg, n.max_qty_kg, n.price_min_per_kg, n.price_max_per_kg) == (
        Decimal("1500.000"), Decimal("3000.000"), Decimal("9.8000"), Decimal("10.5000"))
    n = rules.normalise(check(qty_unit="crate", kg_per_pack=Decimal(12), price_unit="crate",
                              price_min=Decimal(300), price_max=Decimal(360)))
    assert (n.min_qty_kg, n.price_min_per_kg) == (Decimal("12.000"), Decimal("25.0000"))
    # a pack size is needed when either the quantity or the price is in bags / crates
    assert err(price_unit="bag") == "kg_per_pack"
    assert check(qty_unit="kg", price_unit="kg", kg_per_pack=Decimal(50)).kg_per_pack is None  # cleared


@pytest.mark.parametrize("kw,field", [
    (dict(qty_min=Decimal(0)), "qty_min"),
    (dict(qty_min=Decimal(5), qty_max=Decimal(4)), "qty_max"),
    (dict(price_min=Decimal(-1)), "price_min"),
    (dict(price_min=Decimal(12), price_max=Decimal(10)), "price_max"),
    (dict(qty_unit="sack"), "qty_unit"),
    (dict(variety_any=False), "variety_id"),
    (dict(variety_id="maize_h614"), "variety_id"),  # and Any variety: only one
    (dict(grade_code=None), "grade_code"),
    (dict(locations=[]), "locations"),
    (dict(locations=["  ", ""]), "locations"),
    (dict(payment_methods=[]), "payment_methods"),
    (dict(payment_methods=["cheque"]), "payment_methods"),
    (dict(payment_terms="other"), "payment_terms_other"),
    (dict(fulfilment_mode="farmer_delivers"), "delivery_address"),
    (dict(frequency=None), "frequency"),
    (dict(delivery_date_from=None), "delivery_date_from"),
    (dict(delivery_date_from=today() - timedelta(days=1)), "delivery_date_from"),
    (dict(delivery_date_to=today() + timedelta(days=1)), "delivery_date_to"),  # window ends before it starts
    (dict(frequency="weekly", start_date=None, end_date=None), "start_date"),
    (dict(frequency="weekly", start_date=today() + timedelta(days=5), end_date=today() + timedelta(days=5)), "end_date"),
    (dict(frequency="monthly", start_date=today() - timedelta(days=1), end_date=today() + timedelta(days=60)), "start_date"),
    (dict(frequency="weekly", start_date=today(), end_date=today() + timedelta(days=30), preferred_delivery_day=8),
     "preferred_delivery_day"),
])
def test_invalid_answers_name_the_field(kw, field):
    assert err(**kw) == field


def test_other_choices_need_text_and_unused_branches_are_cleared():
    with pytest.raises(rules.RuleError) as e:
        rules.validate(F(grade_code="other"), complete=True, tz="Africa/Nairobi", grade_requires_text=True)
    assert e.value.field == "grade_other_text"
    f = check(payment_terms="other", payment_terms_other="  50% on order,  rest on delivery ")
    assert f.payment_terms_other == "50% on order, rest on delivery"
    f = check(fulfilment_mode="farmer_delivers", delivery_address="Plot 4", collection_notes="gate")
    assert f.collection_notes is None and f.delivery_address == "Plot 4"
    f = check(frequency="monthly", start_date=today() + timedelta(days=1), end_date=today() + timedelta(days=90),
              preferred_delivery_day=31, delivery_date_from=today() + timedelta(days=2))
    assert f.delivery_date_from is None and f.preferred_delivery_day == 31
    f = check(locations=["Nakuru", "nakuru ", " Eldoret"])
    assert f.locations == ["Nakuru", "Eldoret"]  # trimmed, duplicates dropped
    f = check(delivery_date_to=today() + timedelta(days=3))  # a one-day window is a single date
    assert f.delivery_date_to is None


def test_a_draft_may_be_incomplete_but_never_inconsistent():
    f = rules.validate(rules.Fields(crop_id="maize"), complete=False, tz="Africa/Nairobi")
    assert f.crop_id == "maize"
    with pytest.raises(rules.RuleError):
        rules.validate(rules.Fields(crop_id="maize", qty_min=Decimal(5), qty_max=Decimal(1)), complete=False,
                       tz="Africa/Nairobi")
    with pytest.raises(rules.RuleError):
        rules.validate(rules.Fields(), complete=False, tz="Africa/Nairobi")  # the crop is always needed


def test_expiry_is_the_end_of_the_last_day_in_the_buyers_country():
    d = date(2027, 3, 10)
    one = rules.Fields(frequency="one_time", delivery_date_from=d)
    assert rules.expires_at(one, "Africa/Nairobi") == datetime(2027, 3, 10, 21, 0, tzinfo=UTC)  # 00:00 +03:00
    assert rules.expires_at(one, "Asia/Kolkata") == datetime(2027, 3, 10, 18, 30, tzinfo=UTC)  # 00:00 +05:30
    assert rules.expires_at(one, "Africa/Gaborone") == datetime(2027, 3, 10, 22, 0, tzinfo=UTC)  # 00:00 +02:00
    window = rules.Fields(frequency="one_time", delivery_date_from=d, delivery_date_to=date(2027, 3, 15))
    assert rules.expires_at(window, "Africa/Nairobi") == datetime(2027, 3, 15, 21, 0, tzinfo=UTC)
    weekly = rules.Fields(frequency="weekly", start_date=d, end_date=date(2027, 6, 30))
    assert rules.expires_at(weekly, "Africa/Nairobi") == datetime(2027, 6, 30, 21, 0, tzinfo=UTC)
    # "today" is the buyer's local date: 22:30 UTC is already tomorrow in Nairobi
    assert rules.local_today("Africa/Nairobi", datetime(2027, 1, 1, 22, 30, tzinfo=UTC)) == date(2027, 1, 2)


# ================================================================== API: create, read, permissions
async def test_save_a_draft_then_submit_it(ready):
    env = ready
    r = await env.client.post(B, json={"crop_id": "maize", "qty_min": "3"})
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["status"] == "draft" and d["version"] == 1 and "submit" in d["actions"] and d["expires_at"] is None
    r = await env.client.post(f"{B}/{d['id']}/submit", json={"expected_version": 1})
    assert r.status_code == 422 and r.json()["detail"]["field"] == "variety_id"  # incomplete: names the first gap
    r = await env.client.put(f"{B}/{d['id']}", json={**body(), "expected_version": 1})
    assert r.status_code == 200 and r.json()["status"] == "draft" and r.json()["version"] == 2
    r = await env.client.post(f"{B}/{d['id']}/submit", json={"expected_version": 2})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["status"] == "pending_review" and d["submitted_at"] and d["expires_at"]
    assert [h["change_type"] for h in d["history"]] == ["create", "edit", "submit"]
    assert [e.event_type for e in await events(env)] == ["buying_request.submitted"]


async def test_a_submitted_request_has_normalised_values_and_display_strings(ready):
    env = ready
    d = await create(env, qty_min="20", qty_max="40", qty_unit="bag", kg_per_pack="90", price_min="4500",
                     price_max="5400", price_unit="bag")
    assert d["status"] == "pending_review" and d["currency"] == "KES" and d["country"] == "KE"
    assert (d["min_qty_kg"], d["max_qty_kg"]) == (1800, 3600)
    assert (d["price_min_per_kg"], d["price_max_per_kg"]) == (50, 60)
    assert d["quantity_text"] == "20–40 bags (90 kg each)"
    assert d["price_text"] == "KSh 4,500.00–KSh 5,400.00/bag" and d["price_per_kg_text"] == "KSh 50.00–KSh 60.00/kg"
    assert d["locations"] == ["Nakuru", "Eldoret"] and d["variety_label"] == "Any variety"
    assert d["grade_label"] == "Grade A" and d["payment_methods_label"] == "Mobile money"
    exp = datetime.fromisoformat(d["expires_at"])
    assert exp == datetime.combine(today() + timedelta(days=11), datetime.min.time(), NAIROBI).astimezone(UTC)
    weekly = await create(env, frequency="weekly", start_date=str(today() + timedelta(days=1)),
                          end_date=str(today() + timedelta(days=60)), preferred_delivery_day=2, qty_unit="kg",
                          qty_min="500", qty_max="800")
    assert weekly["quantity_text"] == "500–800 kg per week" and "(preferably Tuesdays)" in weekly["dates_text"]


async def test_botswana_buyer_prices_in_pula(env):
    await seed(env)
    await buyer(env, email="kgosi@trade.bw", country="BW", phone="+26771234567")
    d = await create(env)
    assert d["currency"] == "BWP" and d["price_text"] == "P9.80–P10.50/kg"


async def test_catalog_checks(ready):
    env = ready
    for over, field in ((dict(crop_id="teff"), "crop_id"), (dict(crop_id="wheat"), "crop_id"),
                        (dict(variety_any=False, variety_id="beans_rosecoco"), "variety_id"),
                        (dict(grade_code="grade_z"), "grade_code"), (dict(grade_code="other"), "grade_other_text")):
        r = await env.client.post(B, json={**body(**over), "submit": True})
        assert r.status_code == 422 and r.json()["detail"]["field"] == field, (over, r.text)
    d = await create(env, variety_any=False, variety_id="maize_h614", grade_code="other",
                     grade_other_text="Export quality")
    assert d["variety_label"] == "H614" and d["grade_label"] == "Other: Export quality"
    r = await env.client.post(B, json={**body(price_min="9.805"), "submit": True})  # more decimals than money has
    assert r.status_code == 422


@pytest.mark.parametrize("status", ["submitted", "verification_pending", "needs_information", "rejected", "suspended"])
async def test_only_verified_buyers_can_create_or_change(env, status):
    await seed(env)
    await buyer(env, status=status)
    r = await env.client.post(B, json={**body(), "submit": True})
    assert r.status_code == 403 and r.json()["detail"]["code"] == "not_verified"
    defaults = (await env.client.get(f"{B}/form-defaults")).json()
    assert defaults["can_create"] is False and "verified" in defaults["reason"]


async def test_a_suspended_buyer_sees_requests_but_cannot_act(ready):
    env = ready
    d = await create(env)
    async with env.c.db.sessionmaker() as s, s.begin():
        (await s.get(Buyer, uuid.UUID((await env.client.get("/api/me")).json()["id"]))).status = "suspended"
    got = (await env.client.get(f"{B}/{d['id']}")).json()
    assert got["actions"] == []
    r = await env.client.post(f"{B}/{d['id']}/cancel", json={"expected_version": got["version"]})
    assert r.status_code == 403


async def test_a_buyer_from_a_country_not_open_yet_is_told(env):
    await seed(env)
    await buyer(env, country="NG", phone="+2348012345678")
    r = await env.client.post(B, json={"crop_id": "maize"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "country_not_supported"
    assert (await env.client.get(f"{B}/form-defaults")).json()["can_create"] is False


async def test_a_buyer_never_sees_or_changes_another_buyers_request(ready):
    env = ready
    d = await create(env)
    await buyer(env, email="other@buyer.co.ke")
    assert (await env.client.get(f"{B}/{d['id']}")).status_code == 404
    assert (await env.client.put(f"{B}/{d['id']}", json={**body(), "expected_version": 1})).status_code == 404
    for action in ("pause", "resume", "cancel", "submit"):
        assert (await env.client.post(f"{B}/{d['id']}/{action}", json={"expected_version": 1})).status_code == 404
    assert (await env.client.post(f"{B}/{d['id']}/renew", json=body())).status_code == 404
    assert (await env.client.get(B)).json()["total"] == 0


async def test_role_checks(ready):
    env = ready
    assert (await env.client.get(A)).status_code == 403  # a buyer can't use the Ops API
    await env.staff()
    assert (await env.client.get(B)).status_code == 403  # staff don't have buyer requests
    assert (await env.client.get(A)).status_code == 200
    env.client.cookies.clear()
    assert (await env.client.get(B)).status_code == 401
    assert (await env.client.get(A)).status_code == 401
    assert (await env.client.get("/api/reference/crops")).status_code == 401


async def test_reference_data(ready):
    env = ready
    crops = (await env.client.get("/api/reference/crops")).json()["items"]
    assert [c["id"] for c in crops] == ["beans", "maize"]  # active only
    assert [v["name"] for v in (await env.client.get("/api/reference/crops/maize/varieties")).json()["items"]] == ["H614"]
    grades = (await env.client.get("/api/reference/grades")).json()["items"]
    assert [g["code"] for g in grades] == ["any", "grade_a", "other"] and grades[-1]["requires_text"]
    dflt = (await env.client.get(f"{B}/form-defaults")).json()
    assert dflt == {"can_create": True, "reason": None, "country": "KE", "currency": "KES", "currency_symbol": "KSh",
                    "timezone": "Africa/Nairobi", "delivery_address": "Plot 4, Industrial Area, Nairobi"}


async def test_the_country_comes_from_the_phone_on_the_profile_screen(env):
    await env.verified_buyer(email="new@buyer.in")
    r = await env.client.put("/api/buyer/profile", json={"phone": "+91 98765 43210", "buyer_type": "processor",
                                                         "company_name": "Agro India"})
    assert r.status_code == 200, r.text
    async with env.c.db.sessionmaker() as s:
        assert (await s.execute(select(Buyer.country))).scalar_one() == "IN"


# ================================================================== status changes
async def test_the_full_lifecycle(ready):
    env = ready
    d = await create(env)
    assert d["actions"] == ["edit", "cancel"]
    a = await approve(env, d["id"], d["version"])
    assert a["status"] == "active"
    d = (await env.client.get(f"{B}/{d['id']}")).json()
    assert d["status"] == "active" and d["actions"] == ["edit", "pause", "cancel", "renew"]
    d = (await env.client.post(f"{B}/{d['id']}/pause", json={"expected_version": d["version"]})).json()
    assert d["status"] == "paused" and "resume" in d["actions"]
    d = (await env.client.post(f"{B}/{d['id']}/resume", json={"expected_version": d["version"]})).json()
    assert d["status"] == "active"  # no new review
    r = await env.client.post(f"{B}/{d['id']}/cancel", json={"expected_version": d["version"], "reason": "Bought elsewhere"})
    d = r.json()
    assert d["status"] == "cancelled" and d["cancel_reason"] == "Bought elsewhere" and d["actions"] == []
    assert [h["change_type"] for h in d["history"]] == ["submit", "approve", "pause", "resume", "cancel"]
    assert [h["by"] for h in d["history"]] == ["You", "Ezina team", "You", "You", "You"]  # no Ops names for buyers


async def test_editing_an_active_request_sends_it_back_to_review_and_out_of_matching(ready):
    env = ready
    d = await create(env)
    await approve(env, d["id"], d["version"])
    d = (await env.client.get(f"{B}/{d['id']}")).json()
    async with env.c.db.sessionmaker() as s:
        assert len((await s.execute(active_buying_requests())).scalars().all()) == 1
    r = await env.client.put(f"{B}/{d['id']}", json={**body(price_max="11.00"), "expected_version": d["version"]})
    assert r.status_code == 200 and r.json()["status"] == "pending_review"
    async with env.c.db.sessionmaker() as s:
        assert (await s.execute(active_buying_requests())).scalars().all() == []
    ev = await events(env, d["id"])
    assert [e.event_type for e in ev] == ["buying_request.submitted", "buying_request.approved",
                                          "buying_request.submitted"] and ev[-1].payload["after_edit"] is True
    # Ops see what changed since the approved version
    await env.staff()
    detail = (await env.client.get(f"{A}/{d['id']}")).json()
    assert detail["changes_since_approval"]["changes"] == [
        {"field": "price_max", "label": "Maximum price", "before": 10.5, "after": 11.0}]


async def test_editing_a_pending_request_keeps_it_pending_without_a_new_event(ready):
    env = ready
    d = await create(env)
    r = await env.client.put(f"{B}/{d['id']}", json={**body(qty_max="3"), "expected_version": d["version"]})
    assert r.json()["status"] == "pending_review" and r.json()["max_qty_kg"] == 3000
    assert len(await events(env, d["id"])) == 1
    r = await env.client.put(f"{B}/{d['id']}", json={**body(qty_max=None), "expected_version": r.json()["version"]})
    assert r.status_code == 422 and r.json()["detail"]["field"] == "qty_max"  # after submit, edits stay complete


@pytest.mark.parametrize("status,action,code", [
    ("draft", "pause", 409), ("pending_review", "pause", 409), ("active", "resume", 409),
    ("draft", "resume", 409), ("active", "submit", 409), ("cancelled", "cancel", 409), ("expired", "cancel", 409),
    ("rejected", "cancel", 409), ("rejected", "pause", 409), ("draft", "renew", 409), ("pending_review", "renew", 409),
    ("cancelled", "renew", 409), ("rejected", "edit", 409), ("cancelled", "edit", 409), ("expired", "edit", 409),
])
async def test_invalid_transitions_are_refused(ready, status, action, code):
    env = ready
    d = await create(env)
    async with env.c.db.sessionmaker() as s, s.begin():
        await s.execute(update(BuyingRequest).where(BuyingRequest.id == uuid.UUID(d["id"])).values(status=status))
    v = (await env.client.get(f"{B}/{d['id']}")).json()["version"]
    if action == "edit":
        r = await env.client.put(f"{B}/{d['id']}", json={**body(), "expected_version": v})
    elif action == "renew":
        r = await env.client.post(f"{B}/{d['id']}/renew", json=body())
    else:
        r = await env.client.post(f"{B}/{d['id']}/{action}", json={"expected_version": v})
    assert r.status_code == code, r.text


async def test_a_paused_request_past_its_expiry_cannot_resume(ready):
    env = ready
    d = await create(env)
    await approve(env, d["id"], d["version"])
    d = (await env.client.get(f"{B}/{d['id']}")).json()
    d = (await env.client.post(f"{B}/{d['id']}/pause", json={"expected_version": d["version"]})).json()
    async with env.c.db.sessionmaker() as s, s.begin():
        await s.execute(update(BuyingRequest).where(BuyingRequest.id == uuid.UUID(d["id"]))
                        .values(expires_at=utcnow() - timedelta(hours=1)))
    r = await env.client.post(f"{B}/{d['id']}/resume", json={"expected_version": d["version"]})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "expired"


async def test_a_stale_version_is_a_conflict(ready):
    env = ready
    d = await create(env)
    ok = await env.client.put(f"{B}/{d['id']}", json={**body(qty_max="3"), "expected_version": d["version"]})
    assert ok.status_code == 200
    stale = await env.client.put(f"{B}/{d['id']}", json={**body(qty_max="4"), "expected_version": d["version"]})
    assert stale.status_code == 409 and stale.json()["detail"]["code"] == "conflict"
    assert "Reload to see the latest" in stale.json()["detail"]["message"]
    r = await env.client.post(f"{B}/{d['id']}/cancel", json={"expected_version": d["version"]})
    assert r.status_code == 409
    await env.staff()
    r = await env.client.post(f"{A}/{d['id']}/review", json={"action": "approve", "expected_version": d["version"]})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "conflict"


async def test_two_reviewers_at_once_one_wins(ready):
    env = ready
    d = await create(env)
    await env.staff()
    rs = await asyncio.gather(
        env.client.post(f"{A}/{d['id']}/review", json={"action": "approve", "expected_version": d["version"]}),
        env.client.post(f"{A}/{d['id']}/review", json={"action": "reject", "note": "No", "expected_version": d["version"]}),
    )
    assert sorted(r.status_code for r in rs) == [200, 409]
    async with env.c.db.sessionmaker() as s:
        assert len((await s.execute(select(ReviewActionLog))).scalars().all()) == 1


async def test_renew_creates_a_linked_new_request_and_leaves_the_original(ready):
    env = ready
    d = await create(env)
    await approve(env, d["id"], d["version"])
    original = (await env.client.get(f"{B}/{d['id']}")).json()
    new_date = str(today() + timedelta(days=40))
    r = await env.client.post(f"{B}/{d['id']}/renew", json=body(delivery_date_from=new_date))
    assert r.status_code == 201, r.text
    n = r.json()
    assert n["id"] != d["id"] and n["renewed_from_id"] == d["id"] and n["status"] == "pending_review"
    assert n["delivery_date_from"] == new_date and n["history"][0]["change_type"] == "renew"
    after = (await env.client.get(f"{B}/{d['id']}")).json()
    assert after["status"] == "active" and after["expires_at"] == original["expires_at"]
    assert after["version"] == original["version"] and after["renewals"] == [n["id"]]
    assert (await events(env, n["id"]))[0].payload["renewed"] is True
    # an expired request can be renewed too
    async with env.c.db.sessionmaker() as s, s.begin():
        await s.execute(update(BuyingRequest).where(BuyingRequest.id == uuid.UUID(d["id"])).values(status="expired"))
    assert (await env.client.post(f"{B}/{d['id']}/renew", json=body(delivery_date_from=new_date))).status_code == 201


async def test_renew_needs_new_valid_dates(ready):
    env = ready
    d = await create(env)
    await approve(env, d["id"], d["version"])
    r = await env.client.post(f"{B}/{d['id']}/renew", json=body(delivery_date_from=str(today() - timedelta(days=2))))
    assert r.status_code == 422 and r.json()["detail"]["field"] == "delivery_date_from"


# ================================================================== Ops review
async def test_ops_reject_and_request_info_need_a_note_and_are_audited(ready):
    env = ready
    d = await create(env)
    staff = await env.staff()
    for action in ("reject", "request_info"):
        r = await env.client.post(f"{A}/{d['id']}/review", json={"action": action, "note": "  ", "expected_version": 1})
        assert r.status_code == 422 and r.json()["detail"]["field"] == "note"
    r = await env.client.post(f"{A}/{d['id']}/review",
                              json={"action": "request_info", "note": "Price range is unclear", "expected_version": 1})
    assert r.status_code == 200 and r.json()["status"] == "needs_info"
    async with env.c.db.sessionmaker() as s:
        (act,) = (await s.execute(select(ReviewActionLog))).scalars().all()
    assert (act.entity_type, act.action, act.note, act.ops_user_id) == (
        "buying_request", "request_info", "Price range is unclear", staff["id"])
    ev = (await events(env, d["id"]))[-1]
    assert ev.event_type == "buying_request.needs_info" and ev.payload["note"] == "Price range is unclear"
    detail = (await env.client.get(f"{A}/{d['id']}")).json()
    assert detail["review_history"][0]["ops_user_name"] == "Operation User"
    assert detail["history"][-1]["by"] == "Operation User"
    # the buyer sees the note, edits and resubmits
    await as_user(env, "amina@agro.co.ke")
    got = (await env.client.get(f"{B}/{d['id']}")).json()
    assert got["review_note"] == "Price range is unclear" and "submit" in got["actions"]
    r = await env.client.put(f"{B}/{d['id']}", json={**body(price_max="10.00"), "expected_version": got["version"],
                                                    "submit": True})
    assert r.json()["status"] == "pending_review"
    await env.staff()
    r = await env.client.post(f"{A}/{d['id']}/review", json={"action": "reject", "note": "Below market",
                                                             "expected_version": r.json()["version"]})
    assert r.json()["status"] == "rejected"
    assert (await env.client.post(f"{A}/{d['id']}/review",
                                  json={"action": "approve", "expected_version": r.json()["version"]})).status_code == 409


async def test_approval_needs_a_verified_buyer_and_future_dates(ready):
    env = ready
    d = await create(env)
    uid = uuid.UUID((await env.client.get("/api/me")).json()["id"])
    async with env.c.db.sessionmaker() as s, s.begin():
        (await s.get(Buyer, uid)).status = "suspended"
    await env.staff()
    listed = (await env.client.get(A, params={"status": "pending_review"})).json()["items"][0]
    assert listed["can_approve"] is False and "no longer verified" in listed["approve_blocked_reason"]
    r = await env.client.post(f"{A}/{d['id']}/review", json={"action": "approve", "expected_version": 1})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "buyer_not_verified"
    async with env.c.db.sessionmaker() as s, s.begin():
        (await s.get(Buyer, uid)).status = "verified"
        await s.execute(update(BuyingRequest).values(expires_at=utcnow() - timedelta(minutes=1)))
    r = await env.client.post(f"{A}/{d['id']}/review", json={"action": "approve", "expected_version": 1})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "expired"
    r = await env.client.post(f"{A}/{d['id']}/review", json={"action": "reject", "note": "Dates passed",
                                                             "expected_version": 1})
    assert r.status_code == 200  # rejecting is still possible


async def test_ops_queue_filters_counts_and_detail(ready):
    env = ready
    a = await create(env, locations=["Nakuru"])
    b = await create(env, frequency="weekly", start_date=str(today() + timedelta(days=1)),
                     end_date=str(today() + timedelta(days=30)), locations=["Eldoret town"], crop_id="beans")
    await env.client.post(B, json={"crop_id": "maize"})  # a draft
    await env.staff()
    counts = (await env.client.get(f"{A}/counts")).json()
    assert counts["pending_review"] == 2 and counts["draft"] == 1 and counts["all"] == 3

    async def ids(**params):
        return {i["id"] for i in (await env.client.get(A, params=params)).json()["items"]}
    assert await ids(status="pending_review") == {a["id"], b["id"]}
    assert await ids(crop="beans") == {b["id"]}
    assert await ids(frequency="weekly") == {b["id"]}
    assert await ids(location="eldoret") == {b["id"]}
    assert await ids(country="ke", status="pending_review") == {a["id"], b["id"]}
    assert await ids(q="agro ltd", status="pending_review") == {a["id"], b["id"]}
    assert await ids(q="AMINA@agro", crop="maize", status="pending_review") == {a["id"]}
    far = str(today() + timedelta(days=200))
    assert await ids(delivery_from=far) == set()
    assert await ids(delivery_from=str(today() + timedelta(days=20)), delivery_to=far) == {b["id"]}  # overlaps
    assert (await env.client.get(A, params={"status": "bogus"})).status_code == 422
    detail = (await env.client.get(f"{A}/{a['id']}")).json()
    assert detail["buyer"]["company_name"] == "Agro Ltd" and detail["buyer"]["verified"] is True
    assert detail["can_review"] and detail["can_approve"] and detail["price_per_kg_text"] == "KSh 9.80–KSh 10.50/kg"
    assert detail["changes_since_approval"]["changes"] == [] and detail["history"][0]["by"] == "Amina Otieno"
    assert (await env.client.get(f"{A}/{uuid.uuid4()}")).status_code == 404


# ================================================================== expiry job and matching
async def _set(env, rid: str, **values):
    async with env.c.db.sessionmaker() as s, s.begin():
        await s.execute(update(BuyingRequest).where(BuyingRequest.id == uuid.UUID(rid)).values(**values))


async def _status(env, rid: str) -> str:
    async with env.c.db.sessionmaker() as s:
        return (await s.get(BuyingRequest, uuid.UUID(rid))).status


async def _expire(env, now: datetime) -> int:
    async with env.c.db.sessionmaker() as s, s.begin():
        return await service.expire_due(s, now)


async def test_the_expiry_job_uses_the_end_of_the_local_day(ready):
    env = ready
    d = await create(env)  # delivery date: today + 10 days, Nairobi
    end = datetime.combine(today() + timedelta(days=11), datetime.min.time(), NAIROBI)
    assert await _expire(env, end - timedelta(minutes=1)) == 0  # 23:59 on the delivery day: still open
    assert await _status(env, d["id"]) == "pending_review"
    assert await _expire(env, end) == 1
    assert await _status(env, d["id"]) == "expired"
    assert await _expire(env, end + timedelta(hours=2)) == 0  # idempotent
    ev = await events(env, d["id"])
    assert ev[-1].event_type == "buying_request.expired"
    async with env.c.db.sessionmaker() as s:
        h = (await s.execute(select(BuyingRequestHistory).order_by(BuyingRequestHistory.created_at))).scalars().all()[-1]
    assert (h.change_type, h.actor, h.from_status, h.to_status) == ("expire", "system", "pending_review", "expired")


async def test_expiry_for_a_window_and_a_recurring_request_and_each_status(ready):
    env = ready
    window = await create(env, delivery_date_to=str(today() + timedelta(days=20)))
    monthly = await create(env, frequency="monthly", start_date=str(today() + timedelta(days=2)),
                           end_date=str(today() + timedelta(days=90)))
    draft = (await env.client.post(B, json={"crop_id": "maize"})).json()
    after_window = datetime.combine(today() + timedelta(days=21), datetime.min.time(), NAIROBI)
    assert await _expire(env, after_window - timedelta(seconds=1)) == 0
    assert await _expire(env, after_window) == 1 and await _status(env, window["id"]) == "expired"
    await _set(env, monthly["id"], status="paused")
    end = datetime.combine(today() + timedelta(days=91), datetime.min.time(), NAIROBI)
    assert await _expire(env, end) == 1 and await _status(env, monthly["id"]) == "expired"
    assert await _status(env, draft["id"]) == "draft"  # drafts never expire (their dates are checked on submit)
    for st in ("needs_info", "active", "rejected", "cancelled"):
        await _set(env, window["id"], status=st)
        n = await _expire(env, after_window + timedelta(days=200))
        assert n == (1 if st in ("needs_info", "active") else 0), st


async def test_time_zones_differ_per_country(env):
    await seed(env)
    await buyer(env, email="ravi@agro.in", country="IN", phone="+919876543210")
    india = await create(env)
    await buyer(env, email="amina@agro.co.ke")
    kenya = await create(env)
    d = today() + timedelta(days=11)
    ist_end = datetime.combine(d, datetime.min.time(), ZoneInfo("Asia/Kolkata"))  # 18:30 UTC the day before
    eat_end = datetime.combine(d, datetime.min.time(), NAIROBI)  # 21:00 UTC the day before
    assert india["expires_at"] == ist_end.astimezone(UTC).isoformat()
    assert await _expire(env, ist_end) == 1
    assert await _status(env, india["id"]) == "expired" and await _status(env, kenya["id"]) == "pending_review"
    assert await _expire(env, eat_end) == 1


async def test_changing_the_dates_recalculates_the_expiry(ready):
    env = ready
    d = await create(env)
    later = today() + timedelta(days=30)
    r = (await env.client.put(f"{B}/{d['id']}", json={**body(delivery_date_from=str(later)),
                                                      "expected_version": d["version"]})).json()
    assert datetime.fromisoformat(r["expires_at"]) == datetime.combine(
        later + timedelta(days=1), datetime.min.time(), NAIROBI).astimezone(UTC)


async def test_expiring_soon_is_announced_once_without_changing_the_version(ready):
    env = ready
    d = await create(env)
    await approve(env, d["id"], d["version"])
    v = (await env.client.get(f"{B}/{d['id']}")).json()["version"]
    exp = datetime.fromisoformat(d["expires_at"])
    async with env.c.db.sessionmaker() as s, s.begin():
        assert await service.warn_expiring(s, exp - timedelta(days=4)) == 0
    async with env.c.db.sessionmaker() as s, s.begin():
        assert await service.warn_expiring(s, exp - timedelta(days=2)) == 1
    async with env.c.db.sessionmaker() as s, s.begin():
        assert await service.warn_expiring(s, exp - timedelta(days=1)) == 0  # once
    got = (await env.client.get(f"{B}/{d['id']}")).json()
    assert got["version"] == v  # the buyer's open page is still valid
    assert [e.event_type for e in await events(env, d["id"])][-1] == "buying_request.expiring_soon"


async def test_the_dashboard_flags_requests_ending_within_seven_days(ready):
    env = ready
    d = await create(env, delivery_date_from=str(today() + timedelta(days=3)))
    await approve(env, d["id"], d["version"])
    got = (await env.client.get(f"{B}/{d['id']}")).json()
    assert got["expiring_soon"] is True and got["days_left"] in (3, 4) and "renew" in got["actions"]
    far = await create(env, delivery_date_from=str(today() + timedelta(days=30)))
    assert far["expiring_soon"] is False


async def test_matching_uses_only_active_unexpired_requests_of_verified_buyers(ready):
    env = ready
    good = await create(env)
    await approve(env, good["id"], good["version"])
    paused = await create(env)
    await approve(env, paused["id"], paused["version"])
    await _set(env, paused["id"], status="paused")
    pending = await create(env)
    stale = await create(env)
    await approve(env, stale["id"], stale["version"])
    await _set(env, stale["id"], expires_at=utcnow() - timedelta(seconds=1))  # the job hasn't run yet
    await buyer(env, email="other@buyer.co.ke")
    other = await create(env)
    await approve(env, other["id"], other["version"], buyer_email="other@buyer.co.ke")
    async with env.c.db.sessionmaker() as s:
        found = {str(r.id) for r in (await s.execute(active_buying_requests())).scalars()}
    assert found == {good["id"], other["id"]}
    async with env.c.db.sessionmaker() as s, s.begin():  # a suspended buyer drops out at once
        u = (await s.execute(select(User).where(User.email == "other@buyer.co.ke"))).scalar_one()
        (await s.get(Buyer, u.id)).status = "suspended"
    async with env.c.db.sessionmaker() as s:
        assert {str(r.id) for r in (await s.execute(active_buying_requests())).scalars()} == {good["id"]}
    assert pending["status"] == "pending_review"


# ================================================================== the email outbox
async def test_events_become_emails(ready):
    env = ready
    d = await create(env)
    await env.staff()
    await env.client.post(f"{A}/{d['id']}/review", json={"action": "reject", "note": "Price too low",
                                                         "expected_version": d["version"]})
    env.emails.clear()
    assert await process_due(env.c) == 2
    subjects = [e.subject for e in env.emails]
    assert subjects == ["Buying request for Maize received", "Buying request for Maize not approved"]
    assert "Note from the Ezina team: Price too low" in env.emails[1].text
    assert env.emails[1].link.endswith(f"/buyer/requests/{d['id']}") and env.emails[1].to == "amina@agro.co.ke"
    assert {e.status for e in await events(env)} == {"sent"}
    assert await process_due(env.c) == 0


async def test_expiry_emails_link_to_renew(ready):
    env = ready
    d = await create(env)
    await _expire(env, datetime.combine(today() + timedelta(days=11), datetime.min.time(), NAIROBI))
    env.emails.clear()
    await process_due(env.c)
    assert env.emails[-1].subject == "Buying request for Maize expired"
    assert env.emails[-1].link.endswith(f"/buyer/requests/new?renew={d['id']}")


async def test_a_failed_email_is_retried_with_backoff_then_given_up(ready, monkeypatch):
    env = ready
    await create(env)
    env.c.settings.core_email_max_attempts = 3

    async def refuse(email):
        return False
    monkeypatch.setattr(env.c.mailer, "send", refuse)
    assert await process_due(env.c) == 1
    (e,) = await events(env)
    assert (e.status, e.attempts) == ("pending", 1) and "SMTP" in e.last_error
    assert e.next_attempt_at.replace(tzinfo=UTC) > utcnow() + timedelta(seconds=50)  # 60 s backoff
    assert await process_due(env.c) == 0  # not due yet
    for _ in range(2):
        async with env.c.db.sessionmaker() as s, s.begin():
            await s.execute(update(NotificationEvent).values(next_attempt_at=utcnow()))
        await process_due(env.c)
    (e,) = await events(env)
    assert (e.status, e.attempts) == ("failed", 3)
    async with env.c.db.sessionmaker() as s:  # the request itself is untouched
        assert (await s.execute(select(BuyingRequest.status))).scalar_one() == "pending_review"


async def test_no_email_to_a_deactivated_account(ready):
    env = ready
    await create(env)
    async with env.c.db.sessionmaker() as s, s.begin():
        await s.execute(update(User).where(User.email == "amina@agro.co.ke").values(is_active=False))
    env.emails.clear()
    await process_due(env.c)
    assert env.emails == [] and (await events(env))[0].status == "skipped"


async def test_the_whole_story_over_http(ready):
    """Happy path: draft → submit → Ops approve → active (matching) → expiry warning → renew."""
    env = ready
    d = (await env.client.post(B, json={"crop_id": "maize"})).json()
    d = (await env.client.put(f"{B}/{d['id']}", json={**body(), "expected_version": d["version"], "submit": True})).json()
    a = await approve(env, d["id"], d["version"])
    assert a["status"] == "active"
    async with env.c.db.sessionmaker() as s:
        assert [str(r.id) for r in (await s.execute(active_buying_requests())).scalars()] == [d["id"]]
    listing = (await env.client.get(B, params={"status": "active"})).json()
    assert listing["total"] == 1 and listing["counts"]["active"] == 1
    n = (await env.client.post(f"{B}/{d['id']}/renew", json=body(delivery_date_from=str(today() + timedelta(days=45))))).json()
    assert n["status"] == "pending_review" and n["renewed_from_id"] == d["id"]
    await process_due(env.c)
    assert [e.subject.split(" for Maize ")[1] for e in env.emails if "Maize" in e.subject] == [
        "received", "approved", "received"]
