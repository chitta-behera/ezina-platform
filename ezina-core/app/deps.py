"""Request dependencies: DB session, the signed-in user (session cookie), role checks, and the origin check that
protects every state-changing request from cross-site use (CSRF)."""
from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import timedelta
from urllib.parse import urlparse

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.container import Container
from app.database import aware, utcnow
from app.models import Role, User, UserSession
from app.security import token_hash

SESSION_COOKIE = "ezina_session"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def get_container(request: Request) -> Container:
    return request.app.state.container


async def get_session(c: Container = Depends(get_container)) -> AsyncIterator[AsyncSession]:
    async with c.db.sessionmaker() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


def _origin(url: str) -> str:
    p = urlparse(url)
    return f"{p.scheme}://{p.netloc}"


async def same_origin(request: Request, c: Container = Depends(get_container)) -> None:
    """State-changing requests must come from the console itself (Origin, else Referer). Cookies are SameSite=Lax
    too; this is the second line of defence."""
    if request.method in SAFE_METHODS:
        return
    sent = request.headers.get("origin") or (_origin(request.headers["referer"]) if request.headers.get("referer") else None)
    if sent != _origin(c.settings.console_url):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "cross-site request refused")


async def optional_user(
    request: Request, session: AsyncSession = Depends(get_session), c: Container = Depends(get_container)
) -> User | None:
    raw = request.cookies.get(SESSION_COOKIE)
    if not raw:
        return None
    row = (await session.execute(
        select(UserSession).where(UserSession.token_hash == token_hash(raw))
    )).scalar_one_or_none()
    now = utcnow()
    if row is None or row.revoked_at is not None or aware(row.expires_at) < now:
        return None
    user = await session.get(User, row.user_id)
    if user is None or not user.is_active:
        return None
    if now - aware(row.last_seen_at) > timedelta(minutes=5):  # sliding expiry, written at most every 5 minutes
        row.last_seen_at, row.expires_at = now, now + timedelta(days=c.settings.session_days)
    request.state.session_row = row
    return user


async def current_user(user: User | None = Depends(optional_user)) -> User:
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "sign in required")
    return user


def require_roles(*roles: Role):
    allowed = {r.value for r in roles}

    async def dep(user: User = Depends(current_user)) -> User:
        if user.role not in allowed:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "not allowed for your role")
        return user

    return dep
