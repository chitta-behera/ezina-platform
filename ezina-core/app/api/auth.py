"""Sign up, email verification, sign in / out, password reset, invites and Google sign-in.

Responses never reveal whether an email has an account (sign up, resend, forgot password always answer the same).
"""
from __future__ import annotations

import logging
from datetime import timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import google, mailer
from app.accounts import (
    clear_cookie,
    consume_token,
    create_buyer_user,
    issue_token,
    link,
    normalize_email,
    revoke_all_sessions,
    start_session,
    user_by_email,
)
from app.container import Container
from app.database import aware, utcnow
from app.deps import get_container, get_session, optional_user, same_origin
from app.models import TokenPurpose, User
from app.security import hash_password, needs_rehash, password_problem, sign, unsign, verify_password

log = logging.getLogger("ezina.core.auth")
router = APIRouter(prefix="/api/auth", tags=["auth"], dependencies=[Depends(same_origin)])
GOOGLE_COOKIE = "ezina_google"

Name = Annotated[str, Field(min_length=1, max_length=100)]


class SignUp(BaseModel):
    first_name: Name
    last_name: Name
    email: EmailStr
    password: str = Field(max_length=200)
    confirm_password: str = Field(max_length=200)
    accept_terms: bool

    @field_validator("first_name", "last_name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = " ".join(v.split())
        if not v or not any(ch.isalpha() for ch in v):
            raise ValueError("Please enter your name.")
        return v


class SignIn(BaseModel):
    email: EmailStr
    password: str = Field(max_length=200)


class EmailOnly(BaseModel):
    email: EmailStr


class TokenOnly(BaseModel):
    token: str = Field(min_length=10, max_length=200)


class NewPassword(BaseModel):
    token: str = Field(min_length=10, max_length=200)
    password: str = Field(max_length=200)
    confirm_password: str = Field(max_length=200)


def _field_error(field: str, message: str) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, {"field": field, "message": message})


def _check_new_password(password: str, confirm: str, email: str, names: tuple[str, ...]) -> None:
    problem = password_problem(password, email=email, names=names)
    if problem:
        raise _field_error("password", problem)
    if password != confirm:
        raise _field_error("confirm_password", "The passwords don't match.")


async def send_verification(session: AsyncSession, c: Container, user: User) -> None:
    token = await issue_token(session, user, TokenPurpose.VERIFY_EMAIL, c.settings.email_verify_hours)
    await c.mailer.send(mailer.verify_email(user.email, user.first_name, link(c.settings, "/verify-email", token),
                                            c.settings.email_verify_hours))


def me_payload(user: User) -> dict:
    return {"id": str(user.id), "email": user.email, "first_name": user.first_name, "last_name": user.last_name,
            "role": user.role, "email_verified": user.email_verified_at is not None}


# ------------------------------------------------------------------ public config
@router.get("/config")
async def auth_config(c: Container = Depends(get_container)):
    return {"google_enabled": c.settings.google_enabled, "terms_version": c.settings.terms_version}


# ------------------------------------------------------------------ sign up and verification
@router.post("/signup", status_code=201)
async def signup(body: SignUp, session: AsyncSession = Depends(get_session), c: Container = Depends(get_container)):
    if not body.accept_terms:
        raise _field_error("accept_terms", "Please agree to the Terms of Use and Privacy Policy.")
    email = normalize_email(body.email)
    _check_new_password(body.password, body.confirm_password, email, (body.first_name, body.last_name))
    existing = await user_by_email(session, email)
    if existing is not None:
        # same answer as for a new account; the owner of the address gets a note instead of a second account
        if existing.email_verified_at is None and existing.password_hash is not None:
            await send_verification(session, c, existing)
        else:
            await c.mailer.send(mailer.Email(
                existing.email, "Your Ezina account",
                f"Hi {existing.first_name},\n\nSomeone (hopefully you) tried to create an Ezina account with this "
                "email address, but you already have one. Sign in, or reset your password if you forgot it.",
                c.settings.console_url.rstrip("/") + "/signin", "Sign in"))
        return {"status": "verification_sent"}
    user = await create_buyer_user(session, c.settings, email=email, first_name=body.first_name,
                                   last_name=body.last_name, password_hash=hash_password(body.password))
    await send_verification(session, c, user)
    log.info("buyer account created", extra={"user": str(user.id)})
    return {"status": "verification_sent"}


@router.post("/verify-email")
async def verify_email(body: TokenOnly, request: Request, response: Response,
                       session: AsyncSession = Depends(get_session), c: Container = Depends(get_container)):
    user = await consume_token(session, body.token, {TokenPurpose.VERIFY_EMAIL})
    if user is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "This link has expired or was already used.")
    user.email_verified_at = user.email_verified_at or utcnow()
    await start_session(session, c.settings, response, user, request.headers.get("user-agent"))
    return me_payload(user)


@router.post("/resend-verification")
async def resend_verification(body: EmailOnly, session: AsyncSession = Depends(get_session),
                              c: Container = Depends(get_container)):
    user = await user_by_email(session, body.email)
    if user is not None and user.is_active and user.email_verified_at is None and user.password_hash:
        await send_verification(session, c, user)
    return {"status": "sent_if_needed"}


# ------------------------------------------------------------------ sign in / out
@router.post("/signin")
async def signin(body: SignIn, request: Request, response: Response,
                 session: AsyncSession = Depends(get_session), c: Container = Depends(get_container)):
    user = await user_by_email(session, body.email)
    now = utcnow()
    if user is not None and user.locked_until and aware(user.locked_until) > now:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                            "Too many attempts. Please wait a few minutes or reset your password.")
    ok = verify_password(body.password, user.password_hash if user else None)
    if not ok or user is None or not user.is_active:
        if user is not None:
            user.failed_logins = (user.failed_logins or 0) + 1
            if user.failed_logins >= c.settings.login_max_failures:
                user.locked_until, user.failed_logins = now + timedelta(minutes=c.settings.login_lockout_minutes), 0
                log.warning("account locked after failed sign-ins", extra={"user": str(user.id)})
            await session.commit()  # keep the failure count: the error below would roll it back
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong email or password.")
    if user.email_verified_at is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, {"code": "email_not_verified",
                                                        "message": "Please verify your email first."})
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(body.password)
    await start_session(session, c.settings, response, user, request.headers.get("user-agent"))
    return me_payload(user)


@router.post("/signout")
async def signout(request: Request, response: Response, user: User | None = Depends(optional_user),
                  c: Container = Depends(get_container)):
    row = getattr(request.state, "session_row", None)
    if row is not None:
        row.revoked_at = utcnow()
    clear_cookie(response, c.settings)
    return {"status": "signed_out"}


# ------------------------------------------------------------------ password reset and invites
@router.post("/forgot-password")
async def forgot_password(body: EmailOnly, session: AsyncSession = Depends(get_session),
                          c: Container = Depends(get_container)):
    user = await user_by_email(session, body.email)
    if user is not None and user.is_active:
        token = await issue_token(session, user, TokenPurpose.RESET_PASSWORD, c.settings.password_reset_hours)
        await c.mailer.send(mailer.reset_password(user.email, user.first_name,
                                                  link(c.settings, "/reset-password", token),
                                                  c.settings.password_reset_hours))
    return {"status": "sent_if_exists"}


@router.post("/reset-password")
async def reset_password(body: NewPassword, request: Request, response: Response,
                         session: AsyncSession = Depends(get_session), c: Container = Depends(get_container)):
    """Also completes an invite: an operation user sets their first password with the invite link."""
    user = await consume_token(session, body.token, {TokenPurpose.RESET_PASSWORD, TokenPurpose.INVITE})
    if user is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "This link has expired or was already used.")
    _check_new_password(body.password, body.confirm_password, user.email, (user.first_name, user.last_name))
    user.password_hash = hash_password(body.password)
    user.email_verified_at = user.email_verified_at or utcnow()  # the link proves the address
    user.failed_logins, user.locked_until = 0, None
    await revoke_all_sessions(session, user.id)
    await start_session(session, c.settings, response, user, request.headers.get("user-agent"))
    return me_payload(user)


# ------------------------------------------------------------------ Google
@router.get("/google/start")
async def google_start(intent: Literal["signup", "signin"] = "signin", terms: bool = False,
                       c: Container = Depends(get_container)):
    s = c.settings
    if not s.google_enabled or not s.core_secret_key.get_secret_value():
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Google sign-in is not configured.")
    if intent == "signup" and not terms:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Please agree to the Terms of Use and Privacy Policy.")
    verifier, challenge = google.pkce_pair()
    state, nonce = google.secrets.token_urlsafe(24), google.secrets.token_urlsafe(24)
    resp = RedirectResponse(google.authorize_url(s.google_client_id, s.google_redirect_uri, state, nonce, challenge),
                            status_code=302)
    cookie = sign(s.core_secret_key.get_secret_value(),
                  {"state": state, "nonce": nonce, "verifier": verifier, "intent": intent, "terms": terms}, 600)
    resp.set_cookie(GOOGLE_COOKIE, cookie, max_age=600, httponly=True, secure=s.is_https, samesite="lax",
                    path="/api/auth/google")
    return resp


def _to_console(s, path: str) -> RedirectResponse:
    resp = RedirectResponse(s.console_url.rstrip("/") + path, status_code=302)
    resp.delete_cookie(GOOGLE_COOKIE, path="/api/auth/google")
    return resp


@router.get("/google/callback")
async def google_callback(request: Request, code: str | None = Query(None), state: str | None = Query(None),
                          error: str | None = Query(None), session: AsyncSession = Depends(get_session),
                          c: Container = Depends(get_container)):
    s = c.settings
    saved = unsign(s.core_secret_key.get_secret_value(), request.cookies.get(GOOGLE_COOKIE)) \
        if s.core_secret_key.get_secret_value() else None
    if error or not code or saved is None or state != saved.get("state"):
        return _to_console(s, "/signin?error=google")
    try:
        g = await google.exchange(c.http, client_id=s.google_client_id,
                                  client_secret=s.google_client_secret.get_secret_value(),
                                  redirect_uri=s.google_redirect_uri, code=code, verifier=saved["verifier"],
                                  nonce=saved["nonce"])
    except (google.GoogleError, Exception) as e:  # never a 500 page in the middle of sign-in
        log.warning("google sign-in failed", extra={"reason": str(e)[:200]})
        return _to_console(s, "/signin?error=google")

    user = (await session.execute(select(User).where(User.google_sub == g.sub))).scalar_one_or_none()
    if user is None:
        user = await user_by_email(session, g.email)
        if user is not None:  # an existing account with this (Google-verified) address: link Google to it
            user.google_sub = g.sub
            user.email_verified_at = user.email_verified_at or utcnow()
    if user is None:
        if not (saved.get("intent") == "signup" and saved.get("terms")):
            return _to_console(s, "/signup?error=no_account")
        user = await create_buyer_user(session, s, email=g.email, first_name=g.first_name,
                                       last_name=g.last_name or "-", password_hash=None, google_sub=g.sub,
                                       email_verified=True)
        log.info("buyer account created with Google", extra={"user": str(user.id)})
    if not user.is_active:
        return _to_console(s, "/signin?error=inactive")
    resp = _to_console(s, "/")
    await start_session(session, s, resp, user, request.headers.get("user-agent"))
    return resp
