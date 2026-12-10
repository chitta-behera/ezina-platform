"""Service-to-service API for ezina-connect (not proxied by the console, not for browsers).

Authenticated with `Authorization: Bearer <CORE_INTERNAL_TOKEN>`; while the token is not set the whole API answers
404. Paths start with /internal, outside /api.
"""
from __future__ import annotations

import hmac
import uuid

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.buying.models import Country
from app.buying.views import Lookups
from app.container import Container
from app.deps import get_container, get_session
from app.geo.resolve import norm
from app.matching import engine, service
from app.prices.insights import insight
from ezina_domain.models import Crop


async def service_token(authorization: str | None = Header(None), c: Container = Depends(get_container)) -> None:
    token = c.settings.core_internal_token.get_secret_value()
    if not token:
        raise HTTPException(404, "not found")
    sent = (authorization or "").removeprefix("Bearer ").strip()
    if not sent or not hmac.compare_digest(sent, token):
        raise HTTPException(401, "invalid service token")


router = APIRouter(prefix="/internal", tags=["internal"], dependencies=[Depends(service_token)])


class FarmerResponse(BaseModel):
    wa_id: str = Field(min_length=5, max_length=32)
    response: str = Field(pattern="^(interested|not_interested)$")


@router.post("/matches/{match_id}/farmer-response")
async def farmer_response(match_id: uuid.UUID, body: FarmerResponse, session: AsyncSession = Depends(get_session)):
    """The farmer tapped Interested / Not interested. Returns the new status (connect words the reply)."""
    try:
        m = await service.farmer_respond(session, match_id, body.wa_id, body.response)
    except service.MatchError as e:
        if e.code == "not_eligible":
            await session.commit()
        raise HTTPException(e.status_code, {"code": e.code, "message": str(e)}) from None
    return {"match_id": str(m.id), "status": m.status, "farmer_response": m.farmer_response}


@router.get("/prices")
async def prices(crop: str, country: str = Query(..., min_length=2, max_length=2), area: str | None = None,
                 grade: str | None = None, session: AsyncSession = Depends(get_session)):
    """For a later "Check prices" WhatsApp menu item: the published figure for a crop (id or name) and a place."""
    crops = (await session.execute(select(Crop))).scalars().all()
    crop_id = next((c.id for c in crops if norm(crop) in {norm(c.id), *(norm(n) for n in (c.names_by_locale or {}).values()),
                                                          *(norm(a) for a in (c.aliases or []))}), None)
    if crop_id is None or await session.get(Country, country.upper()) is None:
        raise HTTPException(404, {"code": "not_found", "message": "Unknown crop or country."})
    ix = await engine.area_index(session)
    a = (ix.match_text(area, country.upper()) or ix.find_in(area, country.upper())) if area else None
    lk = await Lookups.load(session)
    return await insight(session, country.upper(), crop_id, a.id if a else None, grade, ix, lk.symbol(country.upper()),
                         lk.crops.get(crop_id))
