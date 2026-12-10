"""Accounts: sign up, email verification, sign in / out, lockout, password reset, invites, Google, CSRF."""
from __future__ import annotations

import pytest
from sqlalchemy import select

from app.models import Buyer, User
from tests.conftest import CONSOLE, PASSWORD, now


async def _user(env, email) -> User | None:
    async with env.c.db.sessionmaker() as s:
        return (await s.execute(select(User).where(User.email == email))).scalar_one_or_none()


# ------------------------------------------------------------------ sign up
async def test_signup_creates_an_unverified_buyer_and_sends_a_verification_email(env):
    r = await env.signup(email="  Amina@Agro.co.ke ")
    assert r.status_code == 201 and r.json() == {"status": "verification_sent"}
    u = await _user(env, "amina@agro.co.ke")  # stored lower-case and trimmed
    assert u.role == "buyer" and u.email_verified_at is None and u.terms_accepted_at and u.terms_version
    assert u.password_hash.startswith("$argon2id$") and PASSWORD not in u.password_hash
    mail = env.emails[-1]
    assert mail.to == "amina@agro.co.ke" and mail.link.startswith(f"{CONSOLE}/verify-email?token=")
    async with env.c.db.sessionmaker() as s:
        assert (await s.get(Buyer, u.id)).status == "profile"


@pytest.mark.parametrize("kw,field", [
    ({"terms": False}, "accept_terms"),
    ({"password": "short1"}, "password"),
    ({"password": "onlyletterslong"}, "password"),
    ({"password": "amina2026xyz"}, "password"),  # contains the name
    ({"confirm": "Harvest2026y"}, "confirm_password"),
])
async def test_signup_validation(env, kw, field):
    r = await env.signup(**kw)
    assert r.status_code == 422 and r.json()["detail"]["field"] == field
    assert await _user(env, "amina@agro.co.ke") is None and env.emails == []


async def test_signup_rejects_bad_email_and_blank_names(env):
    assert (await env.signup(email="not-an-email")).status_code == 422
    assert (await env.signup(first="   ")).status_code == 422
    assert (await env.signup(last="123")).status_code == 422


async def test_signup_with_an_existing_email_does_not_reveal_it(env):
    await env.verified_buyer()
    env.client.cookies.clear()
    r = await env.signup()
    assert r.status_code == 201 and r.json() == {"status": "verification_sent"}  # same answer
    assert "already have one" in env.emails[-1].text  # the owner is told instead
    async with env.c.db.sessionmaker() as s:
        assert len((await s.execute(select(User))).scalars().all()) == 1


# ------------------------------------------------------------------ verification and sign in
async def test_unverified_user_cannot_sign_in_until_the_link_is_used(env):
    await env.signup()
    r = await env.signin("amina@agro.co.ke")
    assert r.status_code == 403 and r.json()["detail"]["code"] == "email_not_verified"
    token = env.last_link_token()
    r = await env.client.post("/api/auth/verify-email", json={"token": token})
    assert r.status_code == 200 and r.json()["email_verified"] is True
    me = (await env.client.get("/api/me")).json()  # signed in by the link
    assert me["role"] == "buyer" and me["next"] == "/onboarding/profile"
    assert (await env.client.post("/api/auth/verify-email", json={"token": token})).status_code == 400  # one use


async def test_resend_verification_replaces_the_old_link(env):
    await env.signup()
    old = env.last_link_token()
    assert (await env.client.post("/api/auth/resend-verification", json={"email": "amina@agro.co.ke"})).status_code == 200
    new = env.last_link_token()
    assert new != old
    assert (await env.client.post("/api/auth/verify-email", json={"token": old})).status_code == 400
    assert (await env.client.post("/api/auth/verify-email", json={"token": new})).status_code == 200
    n = len(env.emails)
    await env.client.post("/api/auth/resend-verification", json={"email": "nobody@x.com"})
    assert len(env.emails) == n  # nothing for unknown addresses, same answer


async def test_signin_signout_and_wrong_password(env):
    await env.verified_buyer()
    await env.client.post("/api/auth/signout")
    assert (await env.client.get("/api/me")).status_code == 401
    assert (await env.signin("amina@agro.co.ke", "Wrong2026xx")).status_code == 401
    assert (await env.signin("nobody@agro.co.ke")).status_code == 401  # same error for unknown emails
    r = await env.signin("AMINA@agro.co.ke")
    assert r.status_code == 200 and (await env.client.get("/api/me")).status_code == 200
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie


async def test_repeated_failures_lock_the_account_for_a_while(env):
    await env.verified_buyer()
    for _ in range(env.c.settings.login_max_failures):
        assert (await env.signin("amina@agro.co.ke", "Wrong2026xx")).status_code == 401
    assert (await env.signin("amina@agro.co.ke")).status_code == 429  # even the right password, for now


# ------------------------------------------------------------------ password reset
async def test_forgot_and_reset_password_signs_out_other_sessions(env):
    await env.verified_buyer()
    other = dict(env.client.cookies)
    env.client.cookies.clear()
    assert (await env.client.post("/api/auth/forgot-password", json={"email": "amina@agro.co.ke"})).status_code == 200
    assert env.emails[-1].link.startswith(f"{CONSOLE}/reset-password?token=")
    token = env.last_link_token()
    bad = await env.client.post("/api/auth/reset-password", json={"token": token, "password": "x", "confirm_password": "x"})
    assert bad.status_code == 422
    r = await env.client.post("/api/auth/reset-password",
                              json={"token": token, "password": "NewHarvest2027", "confirm_password": "NewHarvest2027"})
    assert r.status_code == 200
    env.client.cookies.clear()
    env.client.cookies.update(other)
    assert (await env.client.get("/api/me")).status_code == 401  # the old session was revoked
    assert (await env.signin("amina@agro.co.ke", "NewHarvest2027")).status_code == 200
    n = len(env.emails)
    assert (await env.client.post("/api/auth/forgot-password", json={"email": "nobody@x.com"})).status_code == 200
    assert len(env.emails) == n


# ------------------------------------------------------------------ CSRF
async def test_state_changing_requests_from_another_origin_are_refused(env):
    r = await env.client.post("/api/auth/signup", json={}, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    await env.verified_buyer()
    r = await env.client.put("/api/buyer/profile", json={}, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    r = await env.client.get("/api/me", headers={"Origin": "https://evil.example"})
    assert r.status_code == 200  # reads are not state-changing


# ------------------------------------------------------------------ Google
async def _google(env, intent="signup", terms=True, **claims):
    r = await env.client.get("/api/auth/google/start", params={"intent": intent, "terms": str(terms).lower()})
    if r.status_code != 302:
        return r
    loc = r.headers["location"]
    assert loc.startswith("https://accounts.google.com/") and "code_challenge_method=S256" in loc
    state = loc.split("state=")[1].split("&")[0]
    nonce = loc.split("nonce=")[1].split("&")[0]
    env.google.claims = {"iss": "https://accounts.google.com", "aud": env.c.settings.google_client_id,
                         "exp": now() + 300, "nonce": nonce, "sub": "g-123", "email": "Wanjiru@Gmail.com",
                         "email_verified": True, "given_name": "Wanjiru", "family_name": "Kamau", **claims}
    return await env.client.get("/api/auth/google/callback", params={"code": "c0de", "state": state})


async def test_google_signup_creates_a_verified_buyer_without_a_verification_email(env):
    r = await _google(env)
    assert r.status_code == 302 and r.headers["location"] == f"{CONSOLE}/"
    me = (await env.client.get("/api/me")).json()
    assert (me["email"], me["first_name"], me["last_name"], me["role"], me["email_verified"]) == (
        "wanjiru@gmail.com", "Wanjiru", "Kamau", "buyer", True)
    assert me["next"] == "/onboarding/profile" and env.emails == []
    assert env.google.requests[-1]["code_verifier"]  # PKCE


async def test_google_signup_needs_the_terms(env):
    r = await _google(env, terms=False)
    assert r.status_code == 400


async def test_google_signin_without_an_account_goes_to_signup(env):
    r = await _google(env, intent="signin")
    assert r.status_code == 302 and r.headers["location"] == f"{CONSOLE}/signup?error=no_account"
    assert (await env.client.get("/api/me")).status_code == 401


async def test_google_links_to_an_existing_account_with_the_same_email(env):
    await env.verified_buyer(email="wanjiru@gmail.com")
    env.client.cookies.clear()
    r = await _google(env, intent="signin")
    assert r.status_code == 302 and r.headers["location"] == f"{CONSOLE}/"
    u = await _user(env, "wanjiru@gmail.com")
    assert u.google_sub == "g-123"


@pytest.mark.parametrize("claims", [{"aud": "someone-else"}, {"nonce": "wrong"}, {"email_verified": False},
                                    {"iss": "https://evil.example"}, {"exp": 1}])
async def test_google_token_checks(env, claims):
    r = await _google(env, **claims)
    assert r.status_code == 302 and r.headers["location"] == f"{CONSOLE}/signin?error=google"
    assert await _user(env, "wanjiru@gmail.com") is None


async def test_google_callback_with_a_forged_state_is_refused(env):
    await env.client.get("/api/auth/google/start", params={"intent": "signup", "terms": "true"})
    r = await env.client.get("/api/auth/google/callback", params={"code": "c", "state": "forged"})
    assert r.headers["location"] == f"{CONSOLE}/signin?error=google" and env.google.requests == []
