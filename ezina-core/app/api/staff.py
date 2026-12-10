"""Admin & operations: users (admin only) and buyer verification (admin and operation)."""
from __future__ import annotations

import logging
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import mailer
from app.accounts import issue_token, link, normalize_email, revoke_all_sessions, user_by_email
from app.api.buyer import BUYER_TYPE_LABELS, buyer_payload, documents
from app.container import Container
from app.matching import engine
from app.database import utcnow
from app.deps import get_container, get_session, require_roles, same_origin
from app.models import Buyer, BuyerReviewAction, BuyerStatus, Role, TokenPurpose, User

log = logging.getLogger("ezina.core.staff")
router = APIRouter(prefix="/api/staff", tags=["staff"], dependencies=[Depends(same_origin)])
admin_only = require_roles(Role.ADMIN)
staff = require_roles(Role.ADMIN, Role.OPERATION)

S = BuyerStatus
# allowed status changes: (from, to) -> roles that may make them; a note is required where marked
TRANSITIONS: dict[tuple[str, str], set[str]] = {
    (S.SUBMITTED, S.VERIFICATION_PENDING): {Role.ADMIN, Role.OPERATION},
    **{(f, t): {Role.ADMIN, Role.OPERATION}
       for f in (S.SUBMITTED, S.VERIFICATION_PENDING) for t in (S.NEEDS_INFORMATION, S.VERIFIED, S.REJECTED)},
    (S.VERIFIED, S.SUSPENDED): {Role.ADMIN},
    (S.SUSPENDED, S.VERIFIED): {Role.ADMIN},
}
NOTE_REQUIRED = {S.NEEDS_INFORMATION, S.REJECTED, S.SUSPENDED}


def user_row(u: User) -> dict:
    return {"id": str(u.id), "email": u.email, "first_name": u.first_name, "last_name": u.last_name, "role": u.role,
            "is_active": u.is_active, "email_verified": u.email_verified_at is not None,
            "invite_pending": u.role == Role.OPERATION.value and u.password_hash is None and u.google_sub is None,
            "last_login_at": u.last_login_at.isoformat() if u.last_login_at else None,
            "created_at": u.created_at.isoformat() if u.created_at else None}


# ------------------------------------------------------------------ users (admin)
class NewOperationUser(BaseModel):
    first_name: str = Field(min_length=1, max_length=100)
    last_name: str = Field(min_length=1, max_length=100)
    email: EmailStr


class UserUpdate(BaseModel):
    is_active: bool


@router.get("/users")
async def list_users(role: Role | None = None, _: User = Depends(admin_only),
                     session: AsyncSession = Depends(get_session)):
    q = select(User).order_by(User.created_at.desc())
    if role:
        q = q.where(User.role == role.value)
    return {"items": [user_row(u) for u in (await session.execute(q.limit(500))).scalars().all()]}


async def _send_invite(session: AsyncSession, c: Container, user: User) -> None:
    token = await issue_token(session, user, TokenPurpose.INVITE, c.settings.invite_hours)
    await c.mailer.send(mailer.invite(user.email, user.first_name, link(c.settings, "/set-password", token),
                                      c.settings.invite_hours))


@router.post("/users", status_code=201)
async def create_operation_user(body: NewOperationUser, admin: User = Depends(admin_only),
                                session: AsyncSession = Depends(get_session), c: Container = Depends(get_container)):
    if await user_by_email(session, body.email) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, {"field": "email", "message": "A user with this email exists."})
    user = User(email=normalize_email(body.email), first_name=" ".join(body.first_name.split()),
                last_name=" ".join(body.last_name.split()), role=Role.OPERATION.value, created_by=admin.id)
    session.add(user)
    await session.flush()
    await _send_invite(session, c, user)
    log.info("operation user created", extra={"user": str(user.id), "by": str(admin.id)})
    return user_row(user)


@router.post("/users/{user_id}/resend-invite")
async def resend_invite(user_id: uuid.UUID, _: User = Depends(admin_only), session: AsyncSession = Depends(get_session),
                        c: Container = Depends(get_container)):
    user = await session.get(User, user_id)
    if user is None or user.role != Role.OPERATION.value:
        raise HTTPException(404, "operation user not found")
    if user.password_hash is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "This user has already set a password.")
    await _send_invite(session, c, user)
    return user_row(user)


@router.patch("/users/{user_id}")
async def update_user(user_id: uuid.UUID, body: UserUpdate, admin: User = Depends(admin_only),
                      session: AsyncSession = Depends(get_session)):
    user = await session.get(User, user_id)
    if user is None:
        raise HTTPException(404, "user not found")
    if user.id == admin.id and not body.is_active:
        raise HTTPException(status.HTTP_409_CONFLICT, "You can't deactivate your own account.")
    user.is_active = body.is_active
    if not body.is_active:
        await revoke_all_sessions(session, user.id)  # signed out everywhere at once
    return user_row(user)


# ------------------------------------------------------------------ buyers (admin and operation)
@router.get("/buyers")
async def list_buyers(
    status_: BuyerStatus | None = Query(None, alias="status"),
    q: str | None = Query(None, max_length=100),
    _: User = Depends(staff),
    session: AsyncSession = Depends(get_session),
):
    query = select(Buyer, User).join(User, User.id == Buyer.user_id)
    if status_:
        query = query.where(Buyer.status == status_.value)
    if q:
        like = f"%{q.strip().lower()}%"
        query = query.where(or_(func.lower(User.email).like(like), func.lower(User.first_name).like(like),
                                func.lower(User.last_name).like(like), func.lower(Buyer.company_name).like(like)))
    rows = (await session.execute(query.order_by(Buyer.submitted_at.desc().nulls_last(), Buyer.created_at.desc())
                                  .limit(500))).all()
    counts = dict((await session.execute(select(Buyer.status, func.count()).group_by(Buyer.status))).all())
    return {
        "counts": counts,
        "items": [{"id": str(b.user_id), "name": f"{u.first_name} {u.last_name}", "email": u.email,
                   "company_name": b.company_name, "buyer_type": b.buyer_type,
                   "buyer_type_label": BUYER_TYPE_LABELS.get(b.buyer_type or "", None), "status": b.status,
                   "submitted_at": b.submitted_at.isoformat() if b.submitted_at else None} for b, u in rows],
    }


async def _detail(session: AsyncSession, b: Buyer, u: User) -> dict:
    history = (await session.execute(
        select(BuyerReviewAction, User).outerjoin(User, User.id == BuyerReviewAction.actor_id)
        .where(BuyerReviewAction.buyer_id == b.user_id).order_by(BuyerReviewAction.created_at)
    )).all()
    return {
        "id": str(b.user_id), "user": user_row(u), **buyer_payload(b, await documents(session, b.user_id)),
        "buyer_type_label": BUYER_TYPE_LABELS.get(b.buyer_type or "", None),
        "reviewed_at": b.reviewed_at.isoformat() if b.reviewed_at else None,
        "history": [{"from": a.from_status, "to": a.to_status, "note": a.note,
                     "by": f"{actor.first_name} {actor.last_name}" if actor else None,
                     "at": a.created_at.isoformat() if a.created_at else None} for a, actor in history],
    }


async def _load(session: AsyncSession, buyer_id: uuid.UUID) -> tuple[Buyer, User]:
    b = await session.get(Buyer, buyer_id)
    u = await session.get(User, buyer_id) if b else None
    if b is None or u is None:
        raise HTTPException(404, "buyer not found")
    return b, u


@router.get("/buyers/{buyer_id}")
async def get_buyer(buyer_id: uuid.UUID, _: User = Depends(staff), session: AsyncSession = Depends(get_session)):
    b, u = await _load(session, buyer_id)
    detail = await _detail(session, b, u)
    detail["allowed"] = sorted({t for (f, t), _r in TRANSITIONS.items() if f == b.status})
    return detail


class StatusChange(BaseModel):
    to: Literal["verification_pending", "needs_information", "verified", "rejected", "suspended"]
    note: str | None = Field(None, max_length=2000)


@router.post("/buyers/{buyer_id}/status")
async def change_status(buyer_id: uuid.UUID, body: StatusChange, actor: User = Depends(staff),
                        session: AsyncSession = Depends(get_session), c: Container = Depends(get_container)):
    b, u = await _load(session, buyer_id)
    roles = TRANSITIONS.get((b.status, body.to))
    if roles is None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"A buyer that is {b.status} can't be moved to {body.to}.")
    if actor.role not in roles:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only an admin can do this.")
    note = (body.note or "").strip() or None
    if body.to in NOTE_REQUIRED and not note:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, {"field": "note", "message": "Please add a note."})
    before = b.status
    b.status, b.reviewed_by, b.reviewed_at = body.to, actor.id, utcnow()
    b.status_note = note if body.to in (S.NEEDS_INFORMATION, S.REJECTED, S.SUSPENDED) else None
    session.add(BuyerReviewAction(buyer_id=b.user_id, from_status=before, to_status=body.to, note=note,
                                  actor_id=actor.id))
    await session.flush()
    if body.to == S.VERIFIED:  # reinstated (or verified): match their active requests (by the job)
        await engine.trigger(session, "buyer", b.user_id, "buyer_verified")
    elif before == S.VERIFIED:
        await engine.invalidate_for(session, "The buyer is no longer verified.", buyer_id=b.user_id)
    await c.mailer.send(mailer.buyer_status(u.email, u.first_name, body.to, note, c.settings.console_url))
    log.info("buyer status changed", extra={"buyer": str(b.user_id), "from": before, "to": body.to,
                                            "by": str(actor.id)})
    detail = await _detail(session, b, u)
    detail["allowed"] = sorted({t for (f, t), _r in TRANSITIONS.items() if f == b.status})
    return detail
