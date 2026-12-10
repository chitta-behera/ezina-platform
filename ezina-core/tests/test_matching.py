"""Matching: pure rules and scores, eligibility on both sides, idempotency, invalidation, Ops review, notifications
(re-check, daily limit, privacy), farmer replies through the internal API, buyer replies, settings and job locks."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import func, select, update

from app.buying.models import BuyingRequest, NotificationEvent
from app.database import utcnow
from app.geo.models import AdminArea
from app.geo.resolve import default_index, load_csv
from app.jobs import acquire, job_buyer_digest, job_match_nightly, job_match_sweep, job_match_triggers, run_job
from app.matching import rules
from app.matching.config import Config
from app.matching.models import JobLock, JobRun, Match, MatchEvent, MatchTrigger
from app.models import Buyer, User
from ezina_domain.models import CropRegistration, Farmer, FarmerMatchNotification
from tests.test_buying_requests import A as AB
from tests.test_buying_requests import B as BB
from tests.test_buying_requests import as_user, body, buyer, seed, today

M = "/api/admin/matches"
TOKEN = "svc-token-for-tests"
IX = default_index()


# ================================================================== pure rules
def cs(**kw) -> rules.CropSide:
    base = dict(id=1, crop_id="maize", country="KE", harvest_month=date(2027, 3, 1), sale_qty_kg=3000.0,
                variety_id="maize_h614", variety_name="H614", area=IX.get("KE-32-02"), point=(-0.33, 35.94))
    base.update(kw)
    return rules.CropSide(**base)


def rs(**kw) -> rules.RequestSide:
    base = dict(id=2, crop_id="maize", country="KE", start=date(2027, 3, 10), end=date(2027, 3, 10), min_kg=2000.0,
                max_kg=5000.0, variety_any=True, grade_code="any", areas=[("Nakuru", IX.get("KE-32"))])
    base.update(kw)
    return rules.RequestSide(**base)


def ev(c=None, r=None, cfg=None):
    return rules.evaluate(c or cs(), r or rs(), cfg or Config(), IX)


def test_a_perfect_pair_scores_100_with_readable_reasons():
    e = ev()
    assert e.score == 100 and e.flags == []
    assert e.reasons == ["In Nakuru county (Njoro)", "Harvest Mar 2027 inside the delivery window",
                         "Has 3 t (buyer wants 2 t–5 t)", "Buyer accepts any variety", "Buyer accepts any grade"]
    assert sum(p["points"] for p in e.breakdown.values()) == pytest.approx(100)


@pytest.mark.parametrize("c,r,rule", [
    (dict(crop_id="beans"), {}, "crop"),
    (dict(country="IN"), {}, "country"),
    ({}, dict(variety_any=False, variety_id="maize_dh04"), "variety"),
    (dict(sale_qty_kg=0), {}, "quantity"),
    (dict(harvest_month=date(2027, 6, 1)), {}, "timing"),  # 82 days after the delivery date
    (dict(harvest_month=date(2027, 1, 1)), {}, "timing"),  # ends 38 days before
])
def test_hard_rules_skip_the_pair(c, r, rule):
    out = ev(cs(**c), rs(**r))
    assert isinstance(out, rules.Skip) and out.rule == rule


def test_variety_rules():
    exact = ev(r=rs(variety_any=False, variety_id="maize_h614", variety_name="H614"))
    assert exact.breakdown["variety"]["fraction"] == 1 and "Variety H614 matches" in exact.reasons
    unknown = ev(cs(variety_id=None, variety_unknown=True), rs(variety_any=False, variety_id="maize_h614"))
    assert unknown.flags == ["variety_unconfirmed"] and unknown.breakdown["variety"]["fraction"] == 0.5
    other = ev(cs(variety_id=None, variety_other_text="Local white"), rs(variety_any=False, variety_id="maize_h614"))
    assert "variety_unconfirmed" in other.flags and "farmer: 'Local white'" in other.reasons[3]
    typed = ev(cs(variety_id=None, variety_other_text="local white"), rs(variety_any=False, variety_other_text="Local White"))
    assert typed.flags == [] and typed.breakdown["variety"]["fraction"] == 1


def test_timing_window_recurring_and_tolerance():
    # one-time window: harvest month overlaps
    assert ev(r=rs(start=date(2027, 2, 20), end=date(2027, 3, 2))).breakdown["timing"]["fraction"] == 1
    # within the 21-day tolerance after the harvest month ends
    near = ev(r=rs(start=date(2027, 4, 15), end=date(2027, 4, 15)))
    assert near.breakdown["timing"]["fraction"] == 0.5 and "within 15 days" in near.reasons[1]
    # recurring: harvest inside the buying period
    weekly = ev(r=rs(start=date(2027, 1, 1), end=date(2027, 6, 30), recurring=True, per=" per week"))
    assert "inside the buying period" in weekly.reasons[1] and "per week" in weekly.reasons[2]
    # the tolerance comes from the settings
    assert isinstance(ev(r=rs(start=date(2027, 4, 15), end=date(2027, 4, 15)),
                         cfg=Config(timing_tolerance_days=7)), rules.Skip)


def test_quantity_partial_and_above_max():
    part = ev(cs(sale_qty_kg=500.0))
    assert part.flags == ["partial_quantity"] and part.breakdown["quantity"]["fraction"] == 0.25
    assert "Covers 500 kg of 2 t minimum" in part.reasons
    big = ev(cs(sale_qty_kg=8000.0))
    assert big.flags == ["exceeds_max"] and big.breakdown["quantity"]["fraction"] == 1
    assert "Has 8 t; buyer wants up to 5 t" in big.reasons


def test_location_tiers():
    def loc(c=None, r=None):
        e = ev(c or cs(), r or rs())
        return e.breakdown["location"]["fraction"], e.breakdown["location"]["reason"], e.flags
    assert loc(r=rs(areas=[("Njoro", IX.get("KE-32-02"))]))[:2] == (1, "Same sub-county (Njoro)")
    assert loc()[:2] == (1, "In Nakuru county (Njoro)")
    # buyer named another sub-county of the same county: neighbouring
    assert loc(r=rs(areas=[("Molo", IX.get("KE-32-01"))]))[:2] == (rules.PARTIAL, "Same county (Nakuru), near Molo")
    # another county, but the field is close to its centre
    f, reason, _ = loc(cs(area=IX.get("KE-32"), point=(-0.25, 35.5)), rs(areas=[("Kericho", IX.get("KE-35"))]))
    assert f == rules.PARTIAL and reason.startswith("About ") and reason.endswith("km from Kericho")
    assert loc(r=rs(areas=[("Mombasa", IX.get("KE-01"))]))[:2] == (rules.LOW, "Njoro is outside the buyer's sourcing areas")
    f, reason, flags = loc(cs(area=None, point=None))
    assert (f, flags) == (rules.LOW, ["location_unconfirmed"]) and reason == "Farm location not known"
    # an unresolved place the buyer typed still matches the farmer's address text
    assert loc(cs(area=None, point=None, address_text="Plot 9, Kiamba village"),
               rs(areas=[("Kiamba village", None)]))[0] == 1


def test_grade_flag_weights_and_threshold():
    g = ev(r=rs(grade_code="grade_a", grade_label="Grade A"))
    assert g.flags == ["grade_to_confirm"] and g.score == 98  # 5 × 0.5 lost
    # weights come from the settings: only location counts → an out-of-area farm scores 10
    only_loc = Config(weight_location=1, weight_timing=0, weight_quantity=0, weight_variety=0, weight_grade=0)
    assert ev(r=rs(areas=[("Mombasa", IX.get("KE-01"))]), cfg=only_loc).score == 10


def test_place_resolution():
    assert IX.find_in("Plot 4, Njoro, Nakuru County", "KE").id == "KE-32-02"
    assert IX.match_text("Kiambu", "KE").id == "KE-22"  # county beats the sub-county of the same name
    assert IX.match_text("Eldoret", "KE").name == "Uasin Gishu"
    assert IX.find_in("Gaborone", "BW").id == "BW-SE-01" and IX.match_text("Orissa", "IN").name == "Odisha"
    assert IX.nearest(-0.37, 35.94, "KE").name == "Nakuru" and IX.nearest(0, 0, "KE") is None
    assert len([a for a in load_csv() if a.country == "KE" and a.level == 2]) == 290


# ================================================================== database scenarios
async def seed_areas(env) -> None:
    async with env.c.db.sessionmaker() as s, s.begin():
        for level in (1, 2):
            for a in load_csv():
                if a.level == level:
                    s.add(AdminArea(id=a.id, country=a.country, level=a.level, kind=a.kind, parent_id=a.parent_id,
                                    name=a.name, aliases=list(a.aliases), lat=a.lat, lng=a.lng))
            await s.flush()


async def farmer(env, *, status="approved", wa_id="+254711000001", name="Wanjiru Kamau",
                 address="Kiamba Village, Njoro, Nakuru") -> uuid.UUID:
    async with env.c.db.sessionmaker() as s, s.begin():
        f = Farmer(wa_id=wa_id, full_name=name, farmer_type="individual", country="KE", language="en",
                   address_text=address, consent_given=True, consent_text_version="v1", consent_at=utcnow(),
                   status=status, submitted_at=utcnow())
        s.add(f)
        await s.flush()
        return f.id


def harvest_for_delivery() -> date:
    return (today() + timedelta(days=10)).replace(day=1)


async def crop(env, farmer_id, *, status="approved", sale_kg=1500.0, harvest=None, variety="maize_h614",
               lat=-0.33, lng=35.94) -> uuid.UUID:
    async with env.c.db.sessionmaker() as s, s.begin():
        c = CropRegistration(farmer_id=farmer_id, crop_id="maize", latitude=lat, longitude=lng, area_value=2,
                             area_unit="acre", area_hectares=0.81, variety_type="hybrid", variety_id=variety,
                             planting_month=date(2026, 9, 1), expected_harvest_month=harvest or harvest_for_delivery(),
                             expected_qty_value=20, expected_qty_unit="kg", expected_qty_kg=sale_kg * 2,
                             sale_qty_value=sale_kg, sale_qty_kg=sale_kg, status=status, submitted_at=utcnow())
        s.add(c)
        await s.flush()
        return c.id


async def active_request(env, email="amina@agro.co.ke", **over) -> dict:
    """A verified buyer's approved request (signed in as that buyer afterwards)."""
    await as_user(env, email)
    r = await env.client.post(BB, json={**body(**{"locations": ["Nakuru"], "qty_min": "1", "qty_max": "2", **over}),
                                        "submit": True})
    assert r.status_code == 201, r.text
    d = r.json()
    await env.staff()
    a = await env.client.post(f"{AB}/{d['id']}/review", json={"action": "approve", "expected_version": d["version"]})
    assert a.status_code == 200, a.text
    await as_user(env, email)
    return (await env.client.get(f"{BB}/{d['id']}")).json()


@pytest.fixture
async def world(env):
    """Areas, catalog, a verified buyer (signed in) and an approved farmer with an approved crop."""
    env.c.settings.core_internal_token = __import__("pydantic").SecretStr(TOKEN)
    await seed_areas(env)
    await seed(env)
    await buyer(env)
    fid = await farmer(env)
    cid = await crop(env, fid)
    return env, fid, cid


async def matches(env) -> list[Match]:
    async with env.c.db.sessionmaker() as s:
        return list((await s.execute(select(Match).order_by(Match.score.desc()))).scalars().all())


async def triggers(env) -> dict:
    return await job_match_triggers(env.c)


async def set_row(env, model, id_, **values):
    async with env.c.db.sessionmaker() as s, s.begin():
        await s.execute(update(model).where(model.id == id_).values(**values))


async def test_an_approved_request_is_matched_by_the_job_not_in_the_request(world):
    env, fid, cid = world
    req = await active_request(env)
    assert await matches(env) == []  # nothing happens inside the Ops approval
    async with env.c.db.sessionmaker() as s:
        t = (await s.execute(select(MatchTrigger))).scalars().all()
    assert [(x.entity_type, x.reason) for x in t] == [("request", "request_approved")]
    out = await triggers(env)
    assert out["created"] == 1 and out["triggers"] == 1
    (m,) = await matches(env)
    assert (m.status, m.crop_registration_id, str(m.buying_request_id), m.farm_area_id) == (
        "suggested", cid, req["id"], "KE-32-02")
    assert m.score == 98 and m.flags == ["grade_to_confirm"] and m.reasons[0] == "In Nakuru county (Njoro)"
    assert m.snapshot["request"]["min_qty_kg"] == 1000 and m.snapshot["crop"]["sale_qty_kg"] == 1500


async def test_matching_is_idempotent(world):
    env, *_ = world
    await active_request(env)
    await triggers(env)
    for _ in range(2):
        out = await job_match_nightly(env.c)
        assert out["created"] == 0 and out["updated"] == 0
    assert len(await matches(env)) == 1
    async with env.c.db.sessionmaker() as s:
        assert (await s.execute(select(func.count()).select_from(MatchEvent))).scalar_one() == 1


async def test_eligibility_on_both_sides(world):
    env, fid, cid = world
    req = await active_request(env)
    await triggers(env)
    assert len(await matches(env)) == 1
    rid = uuid.UUID(req["id"])
    off = [
        (CropRegistration, cid, dict(status="pending_review"), "The farmer edited the crop (back in review)."),
        (CropRegistration, cid, dict(status="rejected"), "The crop was rejected."),
        (CropRegistration, cid, dict(deleted_at=utcnow()), "The farmer deleted the crop."),
        (Farmer, fid, dict(status="needs_info"), "The farmer is no longer approved (needs info)."),
        (BuyingRequest, rid, dict(status="paused"), "The buyer paused the request."),
        (BuyingRequest, rid, dict(status="cancelled"), "The buyer cancelled the request."),
        (BuyingRequest, rid, dict(expires_at=utcnow() - timedelta(minutes=1)), "The buying request expired."),
    ]
    for model, id_, values, reason in off:
        async with env.c.db.sessionmaker() as s:
            before = {k: getattr(await s.get(model, id_), k) for k in values}
        await set_row(env, model, id_, **values)
        await job_match_sweep(env.c)
        (m,) = await matches(env)
        assert (m.status, m.status_reason) == ("expired" if "expired" in reason else "invalidated", reason), reason
        assert (await job_match_nightly(env.c))["created"] == 0  # never matched while not eligible
        await set_row(env, model, id_, **before)
        out = await job_match_nightly(env.c)  # eligible again: the same row comes back
        (m,) = await matches(env)
        assert m.status == "suggested" and out["revived"] == 1, reason
    # the buyer side: not verified any more, or account deactivated
    uid = uuid.UUID((await env.client.get("/api/me")).json()["id"])
    for model, key, values in ((Buyer, Buyer.user_id, dict(status="suspended")), (User, User.id, dict(is_active=False))):
        async with env.c.db.sessionmaker() as s, s.begin():
            await s.execute(update(model).where(key == uid).values(**values))
        await job_match_sweep(env.c)
        assert (await matches(env))[0].status == "invalidated"
        async with env.c.db.sessionmaker() as s, s.begin():
            await s.execute(update(model).where(key == uid).values(
                **({"status": "verified"} if model is Buyer else {"is_active": True})))
        await job_match_nightly(env.c)


async def test_core_changes_invalidate_at_once_and_resume_rematches(world):
    env, *_ = world
    req = await active_request(env)
    await triggers(env)
    r = await env.client.post(f"{BB}/{req['id']}/pause", json={"expected_version": req["version"]})
    (m,) = await matches(env)
    assert (m.status, m.status_reason) == ("invalidated", "The buyer paused the request.")
    await env.client.post(f"{BB}/{req['id']}/resume", json={"expected_version": r.json()["version"]})
    assert (await triggers(env))["revived"] == 1
    assert (await matches(env))[0].status == "suggested"


async def test_edits_rescore_and_send_approved_matches_back_to_review(world):
    env, fid, cid = world
    await active_request(env)
    await triggers(env)
    (m,) = await matches(env)
    await env.staff()
    await env.client.post(f"{M}/{m.id}/review", json={"action": "approve", "expected_version": m.version})
    # the farmer's crop changes (edited and approved again in ezina-connect / core): fewer kg for sale
    await set_row(env, CropRegistration, cid, sale_qty_kg=500.0, version=2)
    await job_match_nightly(env.c)
    (m,) = await matches(env)
    assert m.status == "suggested" and m.status_reason == "The crop or the request changed."
    assert "partial_quantity" in m.flags and m.score < 98 and m.crop_version == 2
    async with env.c.db.sessionmaker() as s:
        evs = [e.event for e in (await s.execute(select(MatchEvent).order_by(MatchEvent.created_at))).scalars()]
    assert evs == ["created", "approve", "terms_changed"]


async def test_below_threshold_is_not_stored_and_closes_open_matches(world):
    env, fid, cid = world
    await active_request(env, locations=["Mombasa"], qty_min="20", qty_max="30")  # far away, too little
    await triggers(env)
    assert await matches(env) == []  # 10% location, 7.5% of the minimum … below 50
    await active_request(env)
    await triggers(env)
    (m,) = await matches(env)
    await env.client.put("/api/admin/matching-config", json={"threshold": 50})  # buyer: refused (role)
    await env.admin()
    r = await env.client.put("/api/admin/matching-config", json={"threshold": 100, "weight_grade": 0})
    assert r.status_code == 200
    await set_row(env, CropRegistration, cid, sale_qty_kg=500.0)  # half the minimum: 89 < 100
    await job_match_nightly(env.c)
    (m,) = await matches(env)
    assert (m.status, m.status_reason) == ("invalidated", "The score fell below the match threshold.")


# ================================================================== Ops
async def test_ops_queue_detail_group_view_and_review(world):
    env, fid, cid = world
    req = await active_request(env)
    fid2 = await farmer(env, wa_id="+254711000002", name="John Otieno", address="Molo, Nakuru")
    await crop(env, fid2, sale_kg=400.0, lat=None, lng=None, variety=None)
    await triggers(env)
    await env.staff()
    counts = (await env.client.get(f"{M}/counts")).json()
    assert counts["suggested"] == 2 and counts["tab_suggested"] == 2 and counts["all"] == 2
    q = (await env.client.get(M, params={"tab": "suggested"})).json()
    assert [i["score"] for i in q["items"]] == sorted([i["score"] for i in q["items"]], reverse=True)
    assert {i["district"] for i in q["items"]} == {"Njoro, Nakuru", "Molo, Nakuru"}
    assert len((await env.client.get(M, params={"flag": "partial_quantity"})).json()["items"]) == 1
    assert len((await env.client.get(M, params={"district": "KE-32"})).json()["items"]) == 2
    assert len((await env.client.get(M, params={"district": "KE-32-01"})).json()["items"]) == 1
    assert len((await env.client.get(M, params={"score_min": 98})).json()["items"]) == 1
    assert len((await env.client.get(M, params={"q": "otieno"})).json()["items"]) == 2  # farmer John + buyer Amina Otieno
    top = q["items"][0]
    d = (await env.client.get(f"{M}/{top['id']}")).json()
    assert d["crop"]["farm_area"] == "Njoro, Nakuru" and d["crop"]["point"] == [-0.33, 35.94]
    assert d["request"]["areas"][0]["area_id"] == "KE-32" and d["buyer_detail"]["verified"] is True
    assert d["farmer_detail"]["wa_id"] == "+254711000001"  # Ops see everything
    assert d["can"]["approve"] and d["events"][0]["event"] == "created"
    assert d["price"]["insight"]["available"] is False
    g = (await env.client.get(f"{M}/by-request/{req['id']}")).json()
    assert g["total_available_kg"] == 1900 and (g["min_qty_kg"], g["max_qty_kg"]) == (1000, 2000)
    assert g["coverage"] == "within" and len(g["items"]) == 2
    # review: reject needs a reason; stale versions conflict; note; approve
    r = await env.client.post(f"{M}/{top['id']}/review", json={"action": "reject", "expected_version": top["version"]})
    assert r.status_code == 422 and r.json()["detail"]["field"] == "note"
    r = await env.client.post(f"{M}/{top['id']}/review", json={"action": "note", "note": "Call first",
                                                              "expected_version": top["version"]})
    assert r.status_code == 200
    r = await env.client.post(f"{M}/{top['id']}/review", json={"action": "approve", "expected_version": top["version"]})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "conflict"
    v = (await env.client.get(f"{M}/{top['id']}")).json()["version"]
    r = await env.client.post(f"{M}/{top['id']}/review", json={"action": "approve", "expected_version": v})
    assert r.json()["status"] == "ops_approved"
    r = await env.client.post(f"{M}/{top['id']}/review", json={"action": "connect", "expected_version": r.json()["version"]})
    assert r.status_code == 409  # only when both are interested
    other = q["items"][1]
    r = await env.client.post(f"{M}/{other['id']}/review", json={"action": "reject", "note": "Too small",
                                                                "expected_version": other["version"]})
    assert r.json()["status"] == "ops_rejected"
    await job_match_nightly(env.c)
    assert (await env.client.get(f"{M}/{other['id']}")).json()["status"] == "ops_rejected"  # final


async def test_bulk_approve_and_approval_rechecks_eligibility(world):
    env, fid, cid = world
    await active_request(env)
    fid2 = await farmer(env, wa_id="+254711000002")
    await crop(env, fid2)
    await triggers(env)
    a, b = await matches(env)
    await set_row(env, CropRegistration, b.crop_registration_id, status="pending_review")  # sweep hasn't run yet
    await env.staff()
    r = await env.client.post(f"{M}/bulk-approve", json={"items": [
        {"id": str(a.id), "expected_version": a.version}, {"id": str(b.id), "expected_version": b.version},
        {"id": str(uuid.uuid4()), "expected_version": 1}]})
    res = r.json()["results"]
    assert [x["ok"] for x in res] == [True, False, False] and r.json()["approved"] == 1
    assert res[1]["code"] == "not_eligible" and res[2]["code"] == "not_found"
    states = {m.id: m.status for m in await matches(env)}
    assert states == {a.id: "ops_approved", b.id: "invalidated"}


async def test_auto_approve_only_when_switched_on(world):
    env, fid, cid = world
    await active_request(env, grade_code="any")
    fid2 = await farmer(env, wa_id="+254711000002")
    await crop(env, fid2, sale_kg=500.0)  # flagged partial_quantity
    await triggers(env)
    assert (await job_match_sweep(env.c))["auto_approved"] == 0
    await env.admin()
    r = await env.client.put("/api/admin/matching-config", json={"auto_approve_enabled": True, "auto_approve_min_score": 80})
    assert r.status_code == 200
    assert (await job_match_sweep(env.c))["auto_approved"] == 1
    st = {m.flags and "flagged" or "clean": m.status for m in await matches(env)}
    assert st == {"clean": "notified", "flagged": "suggested"}  # approved by the system, then queued at once


async def test_settings_are_validated_audited_and_admin_only(world):
    env, *_ = world
    await env.staff()
    assert (await env.client.get("/api/admin/matching-config")).status_code == 200
    assert (await env.client.put("/api/admin/matching-config", json={"threshold": 60})).status_code == 403
    await env.admin()
    for bad in ({"threshold": 101}, {"auto_approve_enabled": "yes"}, {"nope": 1},
                {"weight_location": 0, "weight_timing": 0, "weight_quantity": 0, "weight_variety": 0, "weight_grade": 0}):
        assert (await env.client.put("/api/admin/matching-config", json=bad)).status_code == 422, bad
    r = (await env.client.put("/api/admin/matching-config", json={"threshold": 60, "timing_tolerance_days": 14})).json()
    vals = {s["key"]: s["value"] for s in r["settings"]}
    assert vals["threshold"] == 60 and vals["timing_tolerance_days"] == 14 and vals["weight_location"] == 40
    assert {(c["key"], c["old_value"], c["new_value"], c["by"]) for c in r["changes"]} == {
        ("threshold", 50, 60, "Ada Admin"), ("timing_tolerance_days", 21, 14, "Ada Admin")}


# ================================================================== notifications, replies, privacy
async def approved_match(env) -> Match:
    await triggers(env)
    (m,) = [x for x in await matches(env) if x.status == "suggested"][:1]
    await env.staff()
    r = await env.client.post(f"{M}/{m.id}/review", json={"action": "approve", "expected_version": m.version})
    assert r.status_code == 200, r.text
    return m


async def farmer_notes(env) -> list[FarmerMatchNotification]:
    async with env.c.db.sessionmaker() as s:
        return list((await s.execute(select(FarmerMatchNotification).order_by(FarmerMatchNotification.created_at))).scalars())


async def test_the_farmer_message_is_queued_with_no_buyer_contact(world):
    env, fid, cid = world
    await active_request(env)
    m = await approved_match(env)
    out = await job_match_sweep(env.c)
    assert out["notifications_queued"] == 1
    (n,) = await farmer_notes(env)
    assert (n.kind, n.status, n.farmer_id, n.match_id) == ("match_found", "pending", fid, m.id)
    p = n.payload
    assert p["buyer"] == "Verified buyer" and p["buyer_type"] == "Buyer" and p["crop_variety"] == "Maize (Any variety)"
    assert p["quantity"] == "1–2 tonnes" and p["price"] == "KSh 9.80–KSh 10.50/kg" and p["district"] == "Nairobi City"
    flat = str(p)
    for secret in ("amina@agro.co.ke", "+254712345678", "Agro Ltd", "Plot 4"):
        assert secret not in flat
    (m,) = await matches(env)
    assert m.status == "notified" and m.notified_farmer_at and m.notified_buyer_at
    # the buyer may show the company name
    await as_user(env, "amina@agro.co.ke")
    assert (await env.client.put("/api/buyer/matching-preferences", json={"show_company_to_farmers": True})).json() == {
        "show_company_to_farmers": True}
    from app.matching.views import farmer_payload
    async with env.c.db.sessionmaker() as s:
        assert (await farmer_payload(s, m))["buyer"] == "Agro Ltd (verified buyer)"


async def test_one_match_message_per_farmer_per_day(world):
    env, fid, cid = world
    await active_request(env)
    await active_request(env, delivery_date_from=str(today() + timedelta(days=12)))
    await triggers(env)
    await env.staff()
    for m in await matches(env):
        await env.client.post(f"{M}/{m.id}/review", json={"action": "approve", "expected_version": m.version})
    out = await job_match_sweep(env.c)
    assert (out["notifications_queued"], out["waiting_daily_limit"]) == (1, 1)
    assert (await job_match_sweep(env.c))["notifications_queued"] == 0  # still the same day
    async with env.c.db.sessionmaker() as s, s.begin():  # a day later
        await s.execute(update(FarmerMatchNotification).values(created_at=utcnow() - timedelta(hours=25)))
    assert (await job_match_sweep(env.c))["notifications_queued"] == 1


async def test_a_stale_match_is_not_sent(world):
    env, fid, cid = world
    req = await active_request(env)
    await approved_match(env)
    await set_row(env, CropRegistration, cid, status="pending_review")  # edited by the farmer, sweep not run yet
    async with env.c.db.sessionmaker() as s, s.begin():
        from app.matching import service
        out = await service.queue_farmer_notifications(s, Config())
    assert out == {"queued": 0, "waiting": 0, "invalidated": 1}
    assert await farmer_notes(env) == [] and (await matches(env))[0].status == "invalidated"
    # a pending message is cancelled when the match closes before it is sent
    await set_row(env, CropRegistration, cid, status="approved")
    await job_match_nightly(env.c)
    await approved_match(env)
    await job_match_sweep(env.c)
    await as_user(env, "amina@agro.co.ke")
    await env.client.post(f"{BB}/{req['id']}/pause", json={"expected_version": req["version"]})
    (n,) = await farmer_notes(env)
    assert (n.status, n.result) == ("cancelled", "cancelled:invalidated")


async def internal(env, match_id, wa_id="+254711000001", response="interested", token=TOKEN):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return await env.client.post(f"/internal/matches/{match_id}/farmer-response",
                                 json={"wa_id": wa_id, "response": response}, headers=headers)


async def test_both_interested_then_connected_shares_contacts(world):
    env, fid, cid = world
    await active_request(env)
    m = await approved_match(env)
    await job_match_sweep(env.c)
    # the buyer sees the match, without the farmer's identity
    await as_user(env, "amina@agro.co.ke")
    (row,) = (await env.client.get("/api/buyer/matches")).json()["items"]
    assert row["farmer"] == "Verified farmer" and row["contact"] is None and row["district"] == "Njoro, Nakuru"
    assert row["harvest_month"] == harvest_for_delivery().strftime("%b %Y") and row["quantity_available"] == "1.5 t"
    assert "Wanjiru" not in str(row) and "+254711000001" not in str(row) and "35.94" not in str(row)
    # the farmer answers through ezina-connect (internal API with the service token)
    assert (await internal(env, m.id, token=None)).status_code == 401
    assert (await internal(env, m.id, token="wrong")).status_code == 401
    assert (await internal(env, m.id, wa_id="+254799999999")).status_code == 404  # someone else's match
    r = await internal(env, m.id)
    assert r.status_code == 200 and r.json()["status"] == "farmer_interested"
    assert (await internal(env, m.id)).json()["status"] == "farmer_interested"  # a double tap changes nothing
    v = (await env.client.get("/api/buyer/matches")).json()["items"][0]
    assert v["farmer_interested"] is True
    r = await env.client.post(f"/api/buyer/matches/{m.id}/respond", json={"response": "interested",
                                                                          "expected_version": v["version"]})
    assert r.json()["status"] == "both_interested" and r.json()["contact"] is None
    await env.staff()
    assert (await env.client.get(f"{M}/counts")).json()["tab_both_interested"] == 1
    d = (await env.client.get(f"{M}/{m.id}")).json()
    r = await env.client.post(f"{M}/{m.id}/review", json={"action": "connect", "expected_version": d["version"]})
    assert r.json()["status"] == "connected"
    connected = [n for n in await farmer_notes(env) if n.kind == "match_connected"][0]
    assert connected.payload["phone"] == "+254712345678" and connected.payload["company"] == "Agro Ltd"
    async with env.c.db.sessionmaker() as s:
        e = (await s.execute(select(NotificationEvent).where(NotificationEvent.event_type == "match.connected"))).scalar_one()
    assert e.payload["phone"] == "+254711000001" and e.payload["farmer_name"] == "Wanjiru Kamau"
    await as_user(env, "amina@agro.co.ke")
    (row,) = (await env.client.get("/api/buyer/matches")).json()["items"]
    assert row["contact"] == {"name": "Wanjiru Kamau", "phone": "+254711000001"}
    from app.notify.dispatcher import process_due
    env.emails.clear()
    await process_due(env.c)
    assert any(x.subject == "You're connected with a farmer for Maize" and "+254711000001" in x.text for x in env.emails)


async def test_a_decline_closes_the_match(world):
    env, *_ = world
    await active_request(env)
    m = await approved_match(env)
    await job_match_sweep(env.c)
    r = await internal(env, m.id, response="not_interested")
    assert r.json()["status"] == "declined"
    await as_user(env, "amina@agro.co.ke")
    r = await env.client.post(f"/api/buyer/matches/{m.id}/respond", json={"response": "interested"})
    assert r.status_code == 409
    (m,) = await matches(env)
    assert (m.declined_by, m.status_reason) == ("farmer", "The farmer is not interested.")


async def test_buyers_only_see_their_own_notified_matches(world):
    env, *_ = world
    await active_request(env)
    await triggers(env)
    (m,) = await matches(env)
    assert (await env.client.get("/api/buyer/matches")).json()["items"] == []  # suggested: not shown yet
    assert (await env.client.post(f"/api/buyer/matches/{m.id}/respond", json={"response": "interested"})).status_code == 404
    await buyer(env, email="other@buyer.co.ke")
    assert (await env.client.get("/api/buyer/matches")).json()["items"] == []
    await env.staff()
    assert (await env.client.get("/api/buyer/matches")).status_code == 403


async def test_the_buyer_digest_is_one_email_a_day(world):
    env, fid, cid = world
    req = await active_request(env)
    fid2 = await farmer(env, wa_id="+254711000002")
    await crop(env, fid2)
    await triggers(env)
    await env.staff()
    for m in await matches(env):
        await env.client.post(f"{M}/{m.id}/review", json={"action": "approve", "expected_version": m.version})
    await job_match_sweep(env.c)  # two farmers: both notified
    assert (await job_buyer_digest(env.c))["emails"] == 1
    assert (await job_buyer_digest(env.c))["emails"] == 0
    from app.notify.dispatcher import process_due
    env.emails.clear()
    await process_due(env.c)
    (mail,) = [e for e in env.emails if "farmer match" in e.subject]
    assert mail.subject == "2 new farmer matches for your buying requests" and "Njoro, Nakuru" in mail.text
    assert "+2547110" not in mail.text
    # one request: the button and the line both open that request's matches, not the dashboard
    assert mail.link == f"{env.c.settings.console_url}/buyer/requests/{req['id']}#matches"
    assert f"Your Maize request:\n- 1.5 t in Njoro, Nakuru" in mail.text and f"Open it: {mail.link}" in mail.text
    # the dashboard list shows the matches on the request
    await as_user(env, "amina@agro.co.ke")
    (row,) = [r for r in (await env.client.get(BB)).json()["items"] if r["id"] == req["id"]]
    assert row["matches"] == {"count": 2, "awaiting_you": 2}
    (m, _) = (await env.client.get("/api/buyer/matches")).json()["items"]
    await env.client.post(f"/api/buyer/matches/{m['id']}/respond", json={"response": "interested", "expected_version": m["version"]})
    (row,) = [r for r in (await env.client.get(BB)).json()["items"] if r["id"] == req["id"]]
    assert row["matches"] == {"count": 2, "awaiting_you": 1}


async def test_a_digest_over_several_requests_links_each_request(world):
    env, fid, cid = world
    a = await active_request(env)
    b = await active_request(env, delivery_date_from=str(today() + timedelta(days=12)))
    fid2 = await farmer(env, wa_id="+254711000002")
    await crop(env, fid2)
    await triggers(env)
    await env.admin()
    assert (await env.client.put("/api/admin/matching-config", json={"farmer_daily_limit": 5})).status_code == 200
    for m in await matches(env):
        await env.client.post(f"{M}/{m.id}/review", json={"action": "approve", "expected_version": m.version})
    await job_match_sweep(env.c)  # 2 farmers × 2 requests, all sent
    await job_buyer_digest(env.c)
    from app.notify.dispatcher import process_due
    env.emails.clear()
    await process_due(env.c)
    (mail,) = [e for e in env.emails if "farmer match" in e.subject]
    assert mail.subject == "4 new farmer matches for your buying requests"
    for rid in (a["id"], b["id"]):
        assert f"Open it: {env.c.settings.console_url}/buyer/requests/{rid}#matches" in mail.text
    assert mail.text.count("Your Maize request:") == 2
    assert mail.link == f"{env.c.settings.console_url}/buyer"  # several requests: the dashboard


def test_html_emails_keep_line_breaks():
    from app.mailer import Email, Mailer
    from app.config import Settings
    msg = Mailer(Settings(_env_file=None))._build(Email("a@b.co", "S", "Hi,\n\nFarmer: X\nPhone: Y", "http://x", "Go"))
    html_part = msg.get_body(("html",)).get_content()
    assert "Farmer: X<br>Phone: Y" in html_part


# ================================================================== jobs
async def test_a_job_never_runs_twice_at_once_and_is_recorded(world):
    env, *_ = world
    async with env.c.db.sessionmaker() as s, s.begin():
        s.add(JobLock(name="match_nightly", holder="other-instance", locked_until=utcnow() + timedelta(minutes=5)))
    assert await run_job(env.c, "match_nightly", job_match_nightly) is None
    async with env.c.db.sessionmaker() as s, s.begin():
        (await s.get(JobLock, "match_nightly")).locked_until = utcnow() - timedelta(seconds=1)  # lease ran out
    assert await run_job(env.c, "match_nightly", job_match_nightly) is not None
    assert await acquire(env.c, "match_nightly", 60)  # released after the run
    await env.admin()
    runs = (await env.client.get("/api/admin/jobs")).json()["items"]
    assert runs[0]["job"] == "match_nightly" and runs[0]["status"] == "ok" and "created" in runs[0]["counts"]
    r = await env.client.post("/api/admin/jobs/price_aggregation/run", json={"start": "2026-11-01", "end": "2026-11-30"})
    assert r.status_code == 200 and r.json()["counts"]["from"] == "2026-10-26"
    assert (await env.client.post("/api/admin/jobs/nope/run", json={})).status_code == 404


async def test_failures_are_recorded(world):
    env, *_ = world

    async def boom(c):
        raise RuntimeError("database went away")
    assert await run_job(env.c, "match_sweep", boom, record="if_work") == {}
    async with env.c.db.sessionmaker() as s:
        run = (await s.execute(select(JobRun))).scalar_one()
    assert run.status == "failed" and "database went away" in run.error


def test_nightly_schedule_uses_the_local_hour():
    from app.jobs import nightly_due_since
    from zoneinfo import ZoneInfo
    utc = ZoneInfo("UTC")
    assert nightly_due_since(datetime(2026, 12, 10, 22, 59, tzinfo=utc), 2, "Africa/Nairobi") is None  # 01:59 local
    at = nightly_due_since(datetime(2026, 12, 10, 23, 0, tzinfo=utc), 2, "Africa/Nairobi")  # 02:00 local, 11 Dec
    assert at.isoformat() == "2026-12-11T02:00:00+03:00"
