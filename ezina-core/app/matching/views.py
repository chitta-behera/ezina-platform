"""What each party sees of a match.

Privacy: before `connected`, farmers see the buyer only as "Verified buyer" (the company name only when the buyer
allows it), the buyer type, a district and the terms; buyers see the farmer only as "Verified farmer", the district
(never the pin), area, harvest month, quantity and photos. Phone numbers, emails, exact locations and company
contacts appear only in the `connected` payloads. Ops see everything.
"""
from __future__ import annotations

import hashlib
import hmac
import time
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.buying.models import BuyingRequest, BuyingRequestLocation
from app.buying.views import FULFILMENT, PAYMENT_TERMS, Lookups, dates_text, price_text, qty_text
from app.config import Settings
from app.geo.resolve import Area, AreaIndex
from app.matching.models import Match, MatchEvent
from app.matching.rules import FLAG_LABELS, month_label, qty
from app.models import Buyer, User
from app.ops_views import signing_key
from ezina_domain.models import CropRegistration, Farmer, Media

BUYER_TYPE = {"individual_trader": "Individual trader", "processor": "Processor", "wholesaler": "Wholesaler",
              "retailer": "Retailer", "exporter": "Exporter", "institution": "Institution", "other": "Buyer"}


def iso(v) -> str | None:
    return v.isoformat() if v is not None else None


def area_label(ix: AreaIndex, a: Area | None) -> str | None:
    if a is None:
        return None
    parent = ix.parent(a)
    return f"{a.name}, {parent.name}" if parent else a.name


async def _ix(session: AsyncSession) -> AreaIndex:
    from app.matching.engine import area_index
    return await area_index(session)


async def _loaded(session: AsyncSession, m: Match):
    crop = await session.get(CropRegistration, m.crop_registration_id)
    farmer = await session.get(Farmer, m.farmer_id)
    req = await session.get(BuyingRequest, m.buying_request_id)
    buyer, user = await session.get(Buyer, m.buyer_id), await session.get(User, m.buyer_id)
    return crop, farmer, req, buyer, user


def buyer_display(b: Buyer | None) -> str:
    if b is not None and b.show_company_to_farmers and b.company_name:
        return f"{b.company_name} (verified buyer)"
    return "Verified buyer"


async def buyer_district(session: AsyncSession, b: Buyer | None, req: BuyingRequest, ix: AreaIndex) -> str | None:
    a = ix.find_in(b.business_address if b else None, req.country)
    if a is None:
        loc = (await session.execute(select(BuyingRequestLocation).where(
            BuyingRequestLocation.buying_request_id == req.id).order_by(BuyingRequestLocation.sort_order))).scalars().first()
        a = ix.get(loc.admin_area_id) if loc else None
    return area_label(ix, a)


def crop_quantity_text(crop: CropRegistration) -> str:
    return qty(float(crop.sale_qty_kg or 0))


def flags_out(m: Match) -> list[dict]:
    return [{"code": f, "label": FLAG_LABELS.get(f, f)} for f in (m.flags or [])]


async def farmer_payload(session: AsyncSession, m: Match) -> dict:
    """The WhatsApp message's facts for the farmer (no buyer contact details)."""
    crop, farmer, req, buyer, _u = await _loaded(session, m)
    lk, ix = await Lookups.load(session), await _ix(session)
    sym = lk.symbol(req.country)
    crop_name = lk.crops.get(req.crop_id, req.crop_id)
    variety = lk.variety(req)
    return {
        "match_id": str(m.id), "crop": crop_name, "crop_variety": f"{crop_name} ({variety})" if variety else crop_name,
        "your_crop": f"{crop_name}, harvest {month_label(crop.expected_harvest_month)}",
        "buyer": buyer_display(buyer), "buyer_type": BUYER_TYPE.get(buyer.buyer_type or "", "Buyer") if buyer else "Buyer",
        "district": await buyer_district(session, buyer, req, ix) or "-",
        "grade": lk.grade(req) or "Any", "quantity": qty_text(req) or "-",
        "price": price_text(sym, req.price_min, req.price_max, req.price_unit) or "-",
        "delivery": dates_text(req) or "-", "fulfilment": FULFILMENT.get(req.fulfilment_mode or "", "-"),
        "payment_terms": (req.payment_terms_other if req.payment_terms == "other"
                          else PAYMENT_TERMS.get(req.payment_terms or "", "-")),
        "reasons": list(m.reasons or [])[:3],
    }


async def connected_contacts(session: AsyncSession, m: Match) -> dict:
    """Only at `connected`: each side gets the other's contact."""
    crop, farmer, req, buyer, user = await _loaded(session, m)
    lk = await Lookups.load(session)
    crop_name = lk.crops.get(req.crop_id, req.crop_id)
    buyer_name = (buyer.contact_person if buyer and buyer.contact_person
                  else f"{user.first_name} {user.last_name}".strip() if user else "the buyer")
    return {
        "for_farmer": {"match_id": str(m.id), "crop": crop_name, "buyer_name": buyer_name,
                       "company": (buyer.company_name if buyer else None) or "-",
                       "phone": (buyer.phone if buyer else None) or "-", "email": user.email if user else "-"},
        "for_buyer": {"match_id": str(m.id), "request_id": str(req.id), "crop": crop_name,
                      "farmer_name": farmer.full_name or farmer.profile_name or "the farmer", "phone": farmer.wa_id,
                      "quantity": crop_quantity_text(crop), "harvest": month_label(crop.expected_harvest_month)},
    }


async def digest_item(session: AsyncSession, m: Match) -> dict:
    crop = await session.get(CropRegistration, m.crop_registration_id)
    lk, ix = await Lookups.load(session), await _ix(session)
    return {"match_id": str(m.id), "request_id": str(m.buying_request_id), "crop": lk.crops.get(m.crop_id, m.crop_id),
            "district": area_label(ix, ix.get(m.farm_area_id)) or "-", "quantity": crop_quantity_text(crop),
            "harvest": month_label(crop.expected_harvest_month), "score": m.score}


# ------------------------------------------------------------------ signed photo links for buyers
def photo_signature(settings: Settings, match_id: str, media_id: str, exp: int) -> str:
    return hmac.new(signing_key(settings).encode(), f"match-photo:{match_id}:{media_id}:{exp}".encode(),
                    hashlib.sha256).hexdigest()


def photo_link(settings: Settings, match_id: uuid.UUID, media_id: uuid.UUID) -> str:
    exp = int(time.time()) + settings.admin_file_url_ttl_seconds
    sig = photo_signature(settings, str(match_id), str(media_id), exp)
    return f"/api/buyer/matches/{match_id}/photos/{media_id}?exp={exp}&sig={sig}"


async def crop_photos(session: AsyncSession, crop_id: uuid.UUID) -> list[Media]:
    return list((await session.execute(select(Media).where(
        Media.owner_type == "crop", Media.owner_id == crop_id, Media.deleted_at.is_(None),
        Media.mime_type.like("image/%")).order_by(Media.created_at))).scalars())


# ------------------------------------------------------------------ rows
async def buyer_row(session: AsyncSession, m: Match, settings: Settings, lk: Lookups, ix: AreaIndex) -> dict:
    crop, farmer, req, _b, _u = await _loaded(session, m)
    connected = m.status == "connected"
    row = {
        "id": str(m.id), "version": m.version, "status": m.status, "score": m.score, "reasons": list(m.reasons or []),
        "flags": flags_out(m), "request_id": str(req.id), "crop_name": lk.crops.get(m.crop_id, m.crop_id),
        "variety": (lk.varieties.get(crop.variety_id or "") if crop.variety_id
                    else crop.variety_other_text or ("Not known" if crop.variety_unknown else None)),
        "district": area_label(ix, ix.get(m.farm_area_id)), "area_hectares": crop.area_hectares,
        "harvest_month": month_label(crop.expected_harvest_month), "quantity_available": crop_quantity_text(crop),
        "quantity_available_kg": float(crop.sale_qty_kg or 0),
        "farmer": "Verified farmer", "photos": [photo_link(settings, m.id, p.id) for p in await crop_photos(session, crop.id)],
        "your_response": m.buyer_response, "farmer_interested": m.farmer_response == "interested",
        "notified_at": iso(m.notified_buyer_at), "can_respond": m.status in ("notified", "farmer_interested",
                                                                             "buyer_interested"),
        "contact": None,
    }
    if connected:
        row["farmer"] = farmer.full_name or "Farmer"
        row["contact"] = {"name": farmer.full_name, "phone": farmer.wa_id}
    return row


async def ops_row(session: AsyncSession, m: Match, lk: Lookups, ix: AreaIndex, cache: dict | None = None) -> dict:
    crop, farmer, req, buyer, user = await _loaded(session, m)
    sym = lk.symbol(req.country) if req else ""
    return {
        "id": str(m.id), "version": m.version, "status": m.status, "status_reason": m.status_reason,
        "score": m.score, "flags": flags_out(m), "reasons": list(m.reasons or []),
        "crop_id": m.crop_id, "crop_name": lk.crops.get(m.crop_id, m.crop_id), "country": m.country,
        "district": area_label(ix, ix.get(m.farm_area_id)), "farm_area_id": m.farm_area_id,
        "crop_registration_id": str(m.crop_registration_id), "buying_request_id": str(m.buying_request_id),
        "farmer": {"id": str(farmer.id), "name": farmer.full_name, "status": farmer.status} if farmer else None,
        "buyer": {"id": str(m.buyer_id), "company_name": buyer.company_name if buyer else None,
                  "name": f"{user.first_name} {user.last_name}".strip() if user else None,
                  "status": buyer.status if buyer else None},
        "harvest_month": month_label(crop.expected_harvest_month) if crop else None,
        "quantity_available": crop_quantity_text(crop) if crop else None,
        "request_quantity": qty_text(req) if req else None,
        "request_price": price_text(sym, req.price_min, req.price_max, req.price_unit) if req else None,
        "request_dates": dates_text(req) if req else None,
        "farmer_response": m.farmer_response, "buyer_response": m.buyer_response, "declined_by": m.declined_by,
        "ops_note": m.ops_note, "created_at": iso(m.created_at), "updated_at": iso(m.updated_at),
        "notified_farmer_at": iso(m.notified_farmer_at), "connected_at": iso(m.connected_at),
    }


def event_row(e: MatchEvent, names: dict[str, str]) -> dict:
    by = {"system": "System", "farmer": "Farmer", "buyer": "Buyer"}.get(e.actor) or names.get(e.actor_id or "", "Ops")
    return {"event": e.event, "from_status": e.from_status, "to_status": e.to_status, "actor": e.actor, "by": by,
            "note": e.note, "at": iso(e.created_at)}
