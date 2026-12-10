"""Account operations shared by the API routes: sessions, one-time email tokens, users."""
from __future__ import annotations

import uuid
from datetime import timedelta

from fastapi import Response
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.database import aware, utcnow
from app.deps import SESSION_COOKIE
from app.models import AuthToken, Buyer, BuyerStatus, Role, TokenPurpose, User, UserSession
from app.security import new_token, token_hash


def normalize_email(email: str) -> str:
    return email.strip().lower()


async def user_by_email(session: AsyncSession, email: str) -> User | None:
    return (await session.execute(select(User).where(User.email == normalize_email(email)))).scalar_one_or_none()


# ------------------------------------------------------------------ sessions
async def start_session(session: AsyncSession, s: Settings, response: Response, user: User,
                        user_agent: str | None = None) -> None:
    raw = new_token()
    now = utcnow()
    session.add(UserSession(user_id=user.id, token_hash=token_hash(raw), created_at=now, last_seen_at=now,
                            expires_at=now + timedelta(days=s.session_days), user_agent=(user_agent or "")[:300]))
    user.last_login_at, user.failed_logins, user.locked_until = now, 0, None
    response.set_cookie(SESSION_COOKIE, raw, max_age=s.session_days * 86400, httponly=True, secure=s.is_https,
                        samesite="lax", path="/")


async def revoke_all_sessions(session: AsyncSession, user_id: uuid.UUID) -> None:
    await session.execute(update(UserSession).where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None))
                          .values(revoked_at=utcnow()))


def clear_cookie(response: Response, s: Settings) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/", secure=s.is_https, httponly=True, samesite="lax")


# ------------------------------------------------------------------ one-time tokens (email links)
async def issue_token(session: AsyncSession, user: User, purpose: TokenPurpose, hours: int) -> str:
    """A new link token; earlier unused tokens of the same purpose stop working."""
    now = utcnow()
    await session.execute(update(AuthToken).where(
        AuthToken.user_id == user.id, AuthToken.purpose == purpose.value, AuthToken.used_at.is_(None)
    ).values(used_at=now))
    raw = new_token()
    session.add(AuthToken(user_id=user.id, purpose=purpose.value, token_hash=token_hash(raw), created_at=now,
                          expires_at=now + timedelta(hours=hours)))
    await session.flush()
    return raw


async def consume_token(session: AsyncSession, raw: str, purposes: set[TokenPurpose]) -> User | None:
    row = (await session.execute(select(AuthToken).where(AuthToken.token_hash == token_hash(raw or "")))).scalar_one_or_none()
    if row is None or row.used_at is not None or row.purpose not in {p.value for p in purposes}:
        return None
    if aware(row.expires_at) < utcnow():
        return None
    row.used_at = utcnow()
    user = await session.get(User, row.user_id)
    return user if user is not None and user.is_active else None


def link(s: Settings, path: str, token: str) -> str:
    return f"{s.console_url.rstrip('/')}{path}?token={token}"


# ------------------------------------------------------------------ users
async def create_buyer_user(session: AsyncSession, s: Settings, *, email: str, first_name: str, last_name: str,
                            password_hash: str | None, google_sub: str | None = None,
                            email_verified: bool = False) -> User:
    now = utcnow()
    user = User(email=normalize_email(email), first_name=first_name.strip(), last_name=last_name.strip(),
                role=Role.BUYER.value, password_hash=password_hash, google_sub=google_sub,
                email_verified_at=now if email_verified else None, terms_version=s.terms_version, terms_accepted_at=now)
    session.add(user)
    await session.flush()
    session.add(Buyer(user_id=user.id, status=BuyerStatus.PROFILE.value))
    await session.flush()
    return user
