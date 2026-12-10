"""Buyer: the matches of the buyer's own requests (from `notified` on, privacy-filtered), Interested / Not
interested, crop photos through signed links, the "show my company name to farmers" setting, and price insights."""
from __future__ import annotations

import hmac
import time
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.buying_requests import buyer_only
from app.buying.views import Lookups
from app.container import Container
from app.deps import get_container, get_session, same_origin
from app.matching import engine, service
from app.matching.models import SHOWN_TO_PARTIES, Match
from app.matching.views import buyer_row, photo_signature
from app.models import Buyer, User
from app.prices.insights import insight
from ezina_domain.file_types import IMAGE_TYPES, sniff_mime
from ezina_domain.models import Media

router = APIRouter(prefix="/api/buyer", tags=["buyer: matches"], dependencies=[Depends(same_origin)])
SHOWN = [s.value for s in SHOWN_TO_PARTIES]


def http(e: service.MatchError) -> HTTPException:
    return HTTPException(e.status_code, {"code": e.code, "message": str(e), "field": e.field})


@router.get("/matches")
async def list_matches(request_id: uuid.UUID | None = None, user: User = Depends(buyer_only),
                       session: AsyncSession = Depends(get_session), c: Container = Depends(get_container)):
    stmt = select(Match).where(Match.buyer_id == user.id, Match.status.in_(SHOWN))
    if request_id:
        stmt = stmt.where(Match.buying_request_id == request_id)
    rows = (await session.execute(stmt.order_by(Match.score.desc(), Match.created_at))).scalars().all()
    lk, ix = await Lookups.load(session), await engine.area_index(session)
    return {"items": [await buyer_row(session, m, c.settings, lk, ix) for m in rows]}


class Respond(BaseModel):
    response: str = Field(pattern="^(interested|not_interested)$")
    expected_version: int | None = None


@router.post("/matches/{match_id}/respond")
async def respond(match_id: uuid.UUID, body: Respond, user: User = Depends(buyer_only),
                  session: AsyncSession = Depends(get_session), c: Container = Depends(get_container)):
    try:
        m = await service.buyer_respond(session, user, match_id, body.response, body.expected_version)
    except service.MatchError as e:
        if e.code == "not_eligible":
            await session.commit()
        raise http(e) from None
    lk, ix = await Lookups.load(session), await engine.area_index(session)
    return await buyer_row(session, m, c.settings, lk, ix)


@router.get("/matches/{match_id}/photos/{media_id}")
async def photo(match_id: uuid.UUID, media_id: uuid.UUID, exp: int = Query(...), sig: str = Query(...),
                user: User = Depends(buyer_only), session: AsyncSession = Depends(get_session),
                c: Container = Depends(get_container)):
    if exp < time.time() or not hmac.compare_digest(sig, photo_signature(c.settings, str(match_id), str(media_id), exp)):
        raise HTTPException(403, "invalid or expired link")
    m = await session.get(Match, match_id)
    media = await session.get(Media, media_id)
    if (m is None or m.buyer_id != user.id or m.status not in SHOWN or media is None or media.deleted_at is not None
            or media.owner_type != "crop" or media.owner_id != m.crop_registration_id):
        raise HTTPException(404, "not found")
    try:
        data = await c.media.get(media.storage_key)
    except Exception:
        raise HTTPException(404, "not found") from None
    mime = sniff_mime(data)
    if mime not in IMAGE_TYPES:  # photos only
        raise HTTPException(404, "not found")
    return Response(data, media_type=mime, headers={"X-Content-Type-Options": "nosniff",
                                                    "Cache-Control": "private, no-store",
                                                    "Content-Security-Policy": "default-src 'none'; sandbox"})


class Preferences(BaseModel):
    show_company_to_farmers: bool


@router.get("/matching-preferences")
async def get_prefs(user: User = Depends(buyer_only), session: AsyncSession = Depends(get_session)):
    b = await session.get(Buyer, user.id)
    return {"show_company_to_farmers": bool(b and b.show_company_to_farmers)}


@router.put("/matching-preferences")
async def put_prefs(body: Preferences, user: User = Depends(buyer_only), session: AsyncSession = Depends(get_session)):
    b = await session.get(Buyer, user.id)
    if b is None:
        raise HTTPException(403, {"code": "not_verified", "message": "Finish your buyer profile first."})
    b.show_company_to_farmers = body.show_company_to_farmers
    return {"show_company_to_farmers": b.show_company_to_farmers}


@router.get("/price-insights")
async def price_insights(crop_id: str, area_id: str | None = None, location: str | None = Query(None, max_length=120),
                         grade: str | None = None, user: User = Depends(buyer_only),
                         session: AsyncSession = Depends(get_session)):
    """Published figures only (≥ the minimum number of buyers for offers); never one buyer's offer."""
    b = await session.get(Buyer, user.id)
    country = b.country if b else None
    if not country:
        return {"available": False, "text": "Not enough data", "message": "Not enough data"}
    ix = await engine.area_index(session)
    if area_id is None and location:
        a = ix.match_text(location, country) or ix.find_in(location, country)
        area_id = a.id if a else None
    lk = await Lookups.load(session)
    return await insight(session, country, crop_id, area_id, grade, ix, lk.symbol(country), lk.crops.get(crop_id))

