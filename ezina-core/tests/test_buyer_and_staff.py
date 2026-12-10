"""Buyer onboarding (profile, business details, documents, submit) and staff: operation users, buyer verification."""
from __future__ import annotations

import io

import pytest
from PIL import Image

from tests.conftest import CONSOLE, PASSWORD


def jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (800, 500), (200, 120, 40)).save(buf, format="JPEG")
    return buf.getvalue()


PDF = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF"
PROFILE = {"phone": "+254 712-345-678", "buyer_type": "wholesaler", "company_name": "Mavuno Traders"}
BUSINESS = {"registration_number": "PVT-2019-7731", "legal_name": "Mavuno Traders Limited", "tax_id": "P051234567Z",
            "business_address": "Kenyatta Ave 12, Nakuru", "website": "mavuno.co.ke", "years_in_operation": 6,
            "contact_person": "Amina Otieno", "contact_designation": "Procurement lead"}


async def onboard(env, profile=PROFILE, business=BUSINESS, cert=True):
    assert (await env.client.put("/api/buyer/profile", json=profile)).status_code == 200
    if cert:
        assert (await env.upload("registration_certificate", PDF, "cert.pdf", "application/pdf")).status_code == 201
    return await env.client.put("/api/buyer/business", json={**business, "submit": True})


# ------------------------------------------------------------------ onboarding screens
async def test_first_login_goes_to_profile_then_business_then_status(env):
    await env.verified_buyer()
    assert (await env.client.get("/api/me")).json()["next"] == "/onboarding/profile"
    r = await env.client.put("/api/buyer/profile", json=PROFILE)
    assert r.status_code == 200 and r.json()["profile"]["phone"] == "+254712345678"
    assert (await env.client.get("/api/me")).json()["next"] == "/onboarding/business"
    await env.upload("registration_certificate", PDF, "cert.pdf", "application/pdf")
    r = await env.client.put("/api/buyer/business", json={**BUSINESS, "submit": True})
    assert r.status_code == 200 and r.json()["status"] == "submitted" and not r.json()["editable"]
    assert r.json()["business"]["website"] == "https://mavuno.co.ke"
    me = (await env.client.get("/api/me")).json()
    assert me["next"] == "/buyer" and me["buyer_status"] == "submitted"


@pytest.mark.parametrize("profile,field", [
    ({**PROFILE, "phone": "0712345678"}, "phone"),  # needs the country code
    ({**PROFILE, "company_name": ""}, "company_name"),  # required for businesses
    ({**PROFILE, "buyer_type": "other"}, "buyer_type_other"),
])
async def test_profile_validation(env, profile, field):
    await env.verified_buyer()
    r = await env.client.put("/api/buyer/profile", json=profile)
    assert r.status_code == 422 and r.json()["detail"]["field"] == field


async def test_business_needs_every_required_field_and_the_certificate(env):
    await env.verified_buyer()
    await env.client.put("/api/buyer/profile", json=PROFILE)
    r = await env.client.put("/api/buyer/business", json={**BUSINESS, "tax_id": "", "submit": True})
    assert r.status_code == 422 and r.json()["detail"]["field"] == "tax_id"
    r = await env.client.put("/api/buyer/business", json={**BUSINESS, "submit": True})
    assert r.status_code == 422 and r.json()["detail"]["field"] == "registration_certificate"
    saved = (await env.client.get("/api/buyer")).json()
    assert saved["business"]["legal_name"] == "Mavuno Traders Limited" and saved["status"] == "business"  # draft kept
    r = await env.client.put("/api/buyer/business", json={**BUSINESS, "website": "not a site", "submit": False})
    assert r.status_code == 422


async def test_individual_trader_needs_only_identity_evidence(env):
    await env.verified_buyer()
    profile = {"phone": "+254712345678", "buyer_type": "individual_trader"}  # no company name needed
    assert (await env.client.put("/api/buyer/profile", json=profile)).status_code == 200
    r = await env.client.put("/api/buyer/business", json={"submit": True})
    assert r.status_code == 422 and r.json()["detail"]["field"] == "identity_evidence"
    assert (await env.upload("identity_evidence", jpeg())).status_code == 201
    r = await env.client.put("/api/buyer/business", json={"submit": True})
    assert r.status_code == 200 and r.json()["status"] == "submitted"


async def test_uploads_use_the_type_of_the_bytes_and_replace_the_previous_one(env):
    await env.verified_buyer()
    await env.client.put("/api/buyer/profile", json=PROFILE)
    r = await env.upload("registration_certificate", jpeg(), "CERT.JPG", "application/octet-stream")
    assert r.status_code == 201 and r.json()["mime"] == "image/jpeg" and r.json()["preview"] == "image"
    bad = await env.upload("registration_certificate", b"<html>hi</html>", "x.pdf", "application/pdf")
    assert bad.status_code == 422
    r2 = await env.upload("registration_certificate", PDF, "cert.pdf", "application/pdf")
    docs = (await env.client.get("/api/buyer")).json()["documents"]
    assert [d["id"] for d in docs] == [r2.json()["id"]] and docs[0]["preview"] == "pdf"
    f = await env.client.get(docs[0]["url"])
    assert f.status_code == 200 and f.headers["content-type"] == "application/pdf"
    assert f.headers["content-disposition"].startswith("inline;")


async def test_another_buyer_cannot_see_my_documents(env):
    await env.verified_buyer()
    await env.client.put("/api/buyer/profile", json=PROFILE)
    url = (await env.upload("registration_certificate", PDF, "c.pdf", "application/pdf")).json()["url"]
    env.client.cookies.clear()
    await env.verified_buyer(email="other@buyer.com")
    assert (await env.client.get(url)).status_code == 404
    env.client.cookies.clear()
    assert (await env.client.get(url)).status_code == 401


async def test_submitted_details_cannot_be_changed(env):
    await env.verified_buyer()
    assert (await onboard(env)).status_code == 200
    assert (await env.client.put("/api/buyer/profile", json=PROFILE)).status_code == 409
    assert (await env.upload("registration_certificate", PDF, "c.pdf", "application/pdf")).status_code == 409


async def test_buyers_cannot_use_staff_endpoints(env):
    await env.verified_buyer()
    assert (await env.client.get("/api/staff/buyers")).status_code == 403
    assert (await env.client.post("/api/staff/users", json={"first_name": "a", "last_name": "b",
                                                             "email": "x@y.com"})).status_code == 403


# ------------------------------------------------------------------ staff: operation users
async def test_admin_creates_an_operation_user_who_sets_a_password_from_the_invite(env):
    await env.admin()
    r = await env.client.post("/api/staff/users", json={"first_name": "Otieno", "last_name": "Ops",
                                                         "email": "Ops1@Ezina.ai"})
    assert r.status_code == 201 and r.json()["role"] == "operation" and r.json()["invite_pending"]
    assert env.emails[-1].to == "ops1@ezina.ai" and "/set-password?token=" in env.emails[-1].link
    dup = await env.client.post("/api/staff/users", json={"first_name": "a", "last_name": "b", "email": "ops1@ezina.ai"})
    assert dup.status_code == 409
    token = env.last_link_token()
    env.client.cookies.clear()
    r = await env.client.post("/api/auth/reset-password",
                              json={"token": token, "password": "OpsDesk2026", "confirm_password": "OpsDesk2026"})
    assert r.status_code == 200 and r.json()["role"] == "operation"
    me = (await env.client.get("/api/me")).json()
    assert me["next"] == "/ops/farmers"
    assert (await env.client.get("/api/staff/buyers")).status_code == 200
    assert (await env.client.get("/api/staff/users")).status_code == 403  # only admins manage users
    assert (await env.client.post("/api/staff/users", json={"first_name": "a", "last_name": "b",
                                                             "email": "z@ezina.ai"})).status_code == 403


async def test_deactivating_a_user_signs_them_out(env):
    await env.admin()
    uid = (await env.client.post("/api/staff/users", json={"first_name": "O", "last_name": "P",
                                                            "email": "ops2@ezina.ai"})).json()["id"]
    token = env.last_link_token()
    admin_cookies = dict(env.client.cookies)
    env.client.cookies.clear()
    await env.client.post("/api/auth/reset-password",
                          json={"token": token, "password": "OpsDesk2026", "confirm_password": "OpsDesk2026"})
    ops_cookies = dict(env.client.cookies)
    env.client.cookies.clear()
    env.client.cookies.update(admin_cookies)
    me = (await env.client.get("/api/me")).json()
    assert (await env.client.patch(f"/api/staff/users/{me['id']}", json={"is_active": False})).status_code == 409
    assert (await env.client.patch(f"/api/staff/users/{uid}", json={"is_active": False})).status_code == 200
    env.client.cookies.clear()
    env.client.cookies.update(ops_cookies)
    assert (await env.client.get("/api/me")).status_code == 401
    assert (await env.signin("ops2@ezina.ai", "OpsDesk2026")).status_code == 401


# ------------------------------------------------------------------ staff: buyer verification
async def _submitted_buyer_and_admin(env):
    await env.verified_buyer()
    assert (await onboard(env)).status_code == 200
    buyer_id = (await env.client.get("/api/me")).json()["id"]
    buyer_cookies = dict(env.client.cookies)
    env.client.cookies.clear()
    await env.admin()
    return buyer_id, buyer_cookies


async def test_verification_flow_with_notes_history_and_emails(env):
    bid, buyer_cookies = await _submitted_buyer_and_admin(env)
    listing = (await env.client.get("/api/staff/buyers", params={"status": "submitted"})).json()
    assert [b["id"] for b in listing["items"]] == [bid] and listing["counts"]["submitted"] == 1
    d = (await env.client.get(f"/api/staff/buyers/{bid}")).json()
    assert d["business"]["tax_id"] == "P051234567Z" and d["documents"][0]["preview"] == "pdf"
    assert "verification_pending" in d["allowed"]
    assert (await env.client.get(d["documents"][0]["url"])).status_code == 200  # staff may open buyer documents

    r = await env.client.post(f"/api/staff/buyers/{bid}/status", json={"to": "verification_pending"})
    assert r.status_code == 200 and r.json()["status"] == "verification_pending"
    r = await env.client.post(f"/api/staff/buyers/{bid}/status", json={"to": "needs_information"})
    assert r.status_code == 422  # a note is required
    r = await env.client.post(f"/api/staff/buyers/{bid}/status",
                              json={"to": "needs_information", "note": "The certificate is blurry."})
    assert r.status_code == 200 and "blurry" in env.emails[-1].text and env.emails[-1].to == "amina@agro.co.ke"

    # the buyer sees the note, fixes it and resubmits
    admin_cookies = dict(env.client.cookies)
    env.client.cookies.clear()
    env.client.cookies.update(buyer_cookies)
    b = (await env.client.get("/api/buyer")).json()
    assert b["status"] == "needs_information" and b["editable"] and b["status_note"] == "The certificate is blurry."
    assert (await env.upload("registration_certificate", PDF, "c2.pdf", "application/pdf")).status_code == 201
    r = await env.client.put("/api/buyer/business", json={**BUSINESS, "submit": True})
    assert r.json()["status"] == "submitted"

    env.client.cookies.clear()
    env.client.cookies.update(admin_cookies)
    assert (await env.client.post(f"/api/staff/buyers/{bid}/status", json={"to": "verified"})).json()["status"] == "verified"
    assert (await env.client.post(f"/api/staff/buyers/{bid}/status", json={"to": "rejected", "note": "x"})).status_code == 409
    r = await env.client.post(f"/api/staff/buyers/{bid}/status", json={"to": "suspended", "note": "Payment dispute"})
    assert r.status_code == 200 and r.json()["allowed"] == ["verified"]
    hist = [(h["from"], h["to"]) for h in r.json()["history"]]
    assert hist == [("business", "submitted"), ("submitted", "verification_pending"),
                    ("verification_pending", "needs_information"), ("needs_information", "submitted"),
                    ("submitted", "verified"), ("verified", "suspended")]


async def test_operation_users_review_but_cannot_suspend(env):
    bid, _ = await _submitted_buyer_and_admin(env)
    await env.client.post("/api/staff/users", json={"first_name": "O", "last_name": "P", "email": "ops3@ezina.ai"})
    token = env.last_link_token()
    env.client.cookies.clear()
    await env.client.post("/api/auth/reset-password",
                          json={"token": token, "password": "OpsDesk2026", "confirm_password": "OpsDesk2026"})
    assert (await env.client.post(f"/api/staff/buyers/{bid}/status", json={"to": "verified"})).status_code == 200
    r = await env.client.post(f"/api/staff/buyers/{bid}/status", json={"to": "suspended", "note": "x"})
    assert r.status_code == 403


async def test_reject_needs_a_note_and_is_final(env):
    bid, _ = await _submitted_buyer_and_admin(env)
    assert (await env.client.post(f"/api/staff/buyers/{bid}/status", json={"to": "rejected"})).status_code == 422
    r = await env.client.post(f"/api/staff/buyers/{bid}/status", json={"to": "rejected", "note": "Not a business"})
    assert r.status_code == 200 and r.json()["allowed"] == []


async def test_search_buyers(env):
    bid, _ = await _submitted_buyer_and_admin(env)
    assert [b["id"] for b in (await env.client.get("/api/staff/buyers", params={"q": "mavuno"})).json()["items"]] == [bid]
    assert (await env.client.get("/api/staff/buyers", params={"q": "nothing"})).json()["items"] == []


def test_cli_password_rules():
    from app.security import password_problem
    assert password_problem(PASSWORD) is None and password_problem("abc") and CONSOLE
