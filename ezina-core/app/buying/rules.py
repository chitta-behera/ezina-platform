"""Buying-request rules with no I/O: validation, unit conversion, expiry, and which actions each status allows.

Drafts may be incomplete (only the crop is needed to save one); submitting and every later edit need a complete,
valid request. Errors are `RuleError(field, message)`; the API returns them as 422 with the field name.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo

from app.buying.models import Frequency, Fulfilment, PaymentMethod, PaymentTerms, RequestStatus, Unit

S = RequestStatus
KG_PER = {Unit.KG: Decimal(1), Unit.TONNE: Decimal(1000)}  # bags and crates: kg_per_pack
PACKS = {Unit.BAG.value, Unit.CRATE.value}
MAX_LOCATIONS = 20
RENEW_WINDOW_DAYS = 7
EXPIRY_WARNING_DAYS = 3

EDITABLE = {S.DRAFT, S.PENDING_REVIEW, S.NEEDS_INFO, S.ACTIVE, S.PAUSED}
BACK_TO_REVIEW = {S.ACTIVE, S.PAUSED}  # an edit sends these back to Ops
SUBMITTABLE = {S.DRAFT, S.NEEDS_INFO}
CANCELLABLE = {S.DRAFT, S.PENDING_REVIEW, S.NEEDS_INFO, S.ACTIVE, S.PAUSED}
RENEWABLE = {S.ACTIVE, S.PAUSED, S.EXPIRED}
EXPIRABLE = {S.ACTIVE, S.PAUSED, S.PENDING_REVIEW, S.NEEDS_INFO}


class RuleError(ValueError):
    def __init__(self, field: str, message: str):
        super().__init__(message)
        self.field = field


@dataclass
class Fields:
    """The buyer's answers, as sent by the form (everything optional here; `validate` decides)."""
    crop_id: str | None = None
    variety_id: str | None = None
    variety_any: bool = False
    variety_other_text: str | None = None
    grade_code: str | None = None
    grade_other_text: str | None = None
    quality_spec_text: str | None = None
    qty_min: Decimal | None = None
    qty_max: Decimal | None = None
    qty_unit: str | None = None
    kg_per_pack: Decimal | None = None
    price_min: Decimal | None = None
    price_max: Decimal | None = None
    price_unit: str | None = None
    frequency: str | None = None
    delivery_date_from: date | None = None
    delivery_date_to: date | None = None
    start_date: date | None = None
    end_date: date | None = None
    preferred_delivery_day: int | None = None
    locations: list[str] = field(default_factory=list)
    fulfilment_mode: str | None = None
    delivery_address: str | None = None
    collection_notes: str | None = None
    packaging_text: str | None = None
    payment_terms: str | None = None
    payment_terms_other: str | None = None
    payment_methods: list[str] = field(default_factory=list)


@dataclass
class Normalised:
    min_qty_kg: Decimal | None
    max_qty_kg: Decimal | None
    price_min_per_kg: Decimal | None
    price_max_per_kg: Decimal | None


def clean(v: str | None) -> str | None:
    v = " ".join((v or "").split())
    return v or None


def _text(v: str | None) -> str | None:  # keeps line breaks (addresses, notes)
    v = (v or "").strip()
    return v or None


def kg_per_unit(unit: str, kg_per_pack: Decimal | None) -> Decimal:
    if unit in PACKS:
        if not kg_per_pack or kg_per_pack <= 0:
            raise RuleError("kg_per_pack", f"Please enter the kg per {unit}.")
        return kg_per_pack
    return KG_PER[Unit(unit)]


def _q(v: Decimal, places: str) -> Decimal:
    return v.quantize(Decimal(places), rounding=ROUND_HALF_UP)


def normalise(f: Fields) -> Normalised:
    """Quantities in kg, prices per kg (None where the answer is missing)."""
    min_kg = max_kg = pmin = pmax = None
    if f.qty_unit and (f.qty_min is not None or f.qty_max is not None):
        k = kg_per_unit(f.qty_unit, f.kg_per_pack)
        min_kg = _q(f.qty_min * k, "0.001") if f.qty_min is not None else None
        max_kg = _q(f.qty_max * k, "0.001") if f.qty_max is not None else None
    if f.price_unit and (f.price_min is not None or f.price_max is not None):
        k = kg_per_unit(f.price_unit, f.kg_per_pack)
        pmin = _q(f.price_min / k, "0.0001") if f.price_min is not None else None
        pmax = _q(f.price_max / k, "0.0001") if f.price_max is not None else None
    return Normalised(min_kg, max_kg, pmin, pmax)


def local_today(tz: str, now: datetime | None = None) -> date:
    return (now or datetime.now(UTC)).astimezone(ZoneInfo(tz)).date()


def last_day(f: Fields) -> date | None:
    if f.frequency == Frequency.ONE_TIME:
        return f.delivery_date_to or f.delivery_date_from
    if f.frequency in (Frequency.WEEKLY, Frequency.MONTHLY):
        return f.end_date
    return None


def expires_at(f: Fields, tz: str) -> datetime | None:
    """The end of the last delivery day in the buyer's country (midnight that follows it), in UTC."""
    d = last_day(f)
    if d is None:
        return None
    return datetime.combine(d + timedelta(days=1), time(0), tzinfo=ZoneInfo(tz)).astimezone(UTC)


def _choice(value: str | None, enum, fld: str, what: str) -> str | None:
    if value is None:
        return None
    try:
        return enum(value).value
    except ValueError:
        raise RuleError(fld, f"Please choose a valid {what}.") from None


def _positive(v: Decimal | None, fld: str, what: str) -> None:
    if v is not None and v <= 0:
        raise RuleError(fld, f"The {what} must be more than 0.")


def validate(f: Fields, *, complete: bool, tz: str, now: datetime | None = None,
             grade_requires_text: bool = False) -> Fields:
    """Check and tidy the answers. `complete`: every required answer must be there (submit, edits after submit);
    otherwise only what was given is checked (drafts). Returns the cleaned Fields (unused branches cleared)."""
    def need(value, fld: str, message: str):
        if complete and (value is None or value == "" or value == []):
            raise RuleError(fld, message)

    need(f.crop_id, "crop_id", "Please choose the crop.")
    if not f.crop_id:
        raise RuleError("crop_id", "Please choose the crop.")  # even a draft needs the crop

    # variety: exactly one of a listed variety, any variety, or a typed one
    f.variety_other_text = clean(f.variety_other_text)
    chosen = [x for x in (f.variety_id, f.variety_any or None, f.variety_other_text) if x]
    if len(chosen) > 1:
        raise RuleError("variety_id", "Choose one variety, Any variety, or type another.")
    need(chosen or None, "variety_id", "Please choose the variety, or Any variety.")

    # grade
    f.grade_other_text, f.quality_spec_text = clean(f.grade_other_text), _text(f.quality_spec_text)
    need(f.grade_code, "grade_code", "Please choose the grade.")
    if f.grade_code and grade_requires_text and not f.grade_other_text and complete:
        raise RuleError("grade_other_text", "Please describe the grade.")
    if not grade_requires_text:
        f.grade_other_text = None

    # quantity
    f.qty_unit = _choice(f.qty_unit, Unit, "qty_unit", "quantity unit")
    need(f.qty_min, "qty_min", "Please enter the minimum quantity.")
    need(f.qty_max, "qty_max", "Please enter the maximum quantity.")
    need(f.qty_unit, "qty_unit", "Please choose the quantity unit.")
    _positive(f.qty_min, "qty_min", "minimum quantity")
    _positive(f.qty_max, "qty_max", "maximum quantity")
    if f.qty_min is not None and f.qty_max is not None and f.qty_max < f.qty_min:
        raise RuleError("qty_max", "The maximum quantity can't be less than the minimum.")

    # price
    f.price_unit = _choice(f.price_unit, Unit, "price_unit", "price unit")
    need(f.price_min, "price_min", "Please enter the minimum price.")
    need(f.price_max, "price_max", "Please enter the maximum price.")
    need(f.price_unit, "price_unit", "Please choose what the price is per.")
    _positive(f.price_min, "price_min", "minimum price")
    _positive(f.price_max, "price_max", "maximum price")
    if f.price_min is not None and f.price_max is not None and f.price_max < f.price_min:
        raise RuleError("price_max", "The maximum price can't be less than the minimum.")

    # bags and crates need their weight (for the quantity or the price)
    if (f.qty_unit in PACKS or f.price_unit in PACKS):
        _positive(f.kg_per_pack, "kg_per_pack", "kg per bag / crate")
        pack = f.qty_unit if f.qty_unit in PACKS else f.price_unit
        need(f.kg_per_pack, "kg_per_pack", f"Please enter the kg per {pack}.")
    else:
        f.kg_per_pack = None

    # frequency and dates
    f.frequency = _choice(f.frequency, Frequency, "frequency", "purchase frequency")
    need(f.frequency, "frequency", "Please choose how often you buy.")
    today = local_today(tz, now)
    if f.frequency == Frequency.ONE_TIME:
        f.start_date = f.end_date = f.preferred_delivery_day = None
        need(f.delivery_date_from, "delivery_date_from", "Please choose the delivery date.")
        if f.delivery_date_to is not None and f.delivery_date_from is None:
            raise RuleError("delivery_date_from", "Please choose the first day of the delivery window.")
        if f.delivery_date_from and f.delivery_date_to and f.delivery_date_to < f.delivery_date_from:
            raise RuleError("delivery_date_to", "The window can't end before it starts.")
        if f.delivery_date_to == f.delivery_date_from:
            f.delivery_date_to = None  # a one-day window is a single date
        if complete and f.delivery_date_from and f.delivery_date_from < today:
            raise RuleError("delivery_date_from", "The delivery date can't be in the past.")
    elif f.frequency in (Frequency.WEEKLY, Frequency.MONTHLY):
        f.delivery_date_from = f.delivery_date_to = None
        need(f.start_date, "start_date", "Please choose the start date.")
        need(f.end_date, "end_date", "Please choose the end date.")
        if f.start_date and f.end_date and f.end_date <= f.start_date:
            raise RuleError("end_date", "The end date must be after the start date.")
        if complete and f.start_date and f.start_date < today:
            raise RuleError("start_date", "The start date can't be in the past.")
        day = f.preferred_delivery_day
        if day is not None:
            top = 7 if f.frequency == Frequency.WEEKLY else 31
            if not 1 <= day <= top:
                raise RuleError("preferred_delivery_day", "Please choose a valid delivery day.")

    # sourcing locations (free text for now)
    seen, locs = set(), []
    for raw in f.locations or []:
        loc = clean(raw)
        if loc and loc.lower() not in seen:
            if len(loc) > 120:
                raise RuleError("locations", "A location name is too long (120 characters at most).")
            seen.add(loc.lower())
            locs.append(loc)
    if len(locs) > MAX_LOCATIONS:
        raise RuleError("locations", f"Add at most {MAX_LOCATIONS} locations.")
    f.locations = locs
    need(locs, "locations", "Please add at least one sourcing location.")

    # collection or delivery
    f.fulfilment_mode = _choice(f.fulfilment_mode, Fulfilment, "fulfilment_mode", "option")
    need(f.fulfilment_mode, "fulfilment_mode", "Please choose collection or delivery.")
    f.delivery_address, f.collection_notes = _text(f.delivery_address), _text(f.collection_notes)
    if f.fulfilment_mode == Fulfilment.FARMER_DELIVERS:
        f.collection_notes = None
        need(f.delivery_address, "delivery_address", "Please enter the delivery address.")
    elif f.fulfilment_mode == Fulfilment.BUYER_COLLECTS:
        f.delivery_address = None

    # packaging and payment
    f.packaging_text = clean(f.packaging_text)
    f.payment_terms = _choice(f.payment_terms, PaymentTerms, "payment_terms", "payment term")
    need(f.payment_terms, "payment_terms", "Please choose the payment terms.")
    f.payment_terms_other = clean(f.payment_terms_other)
    if f.payment_terms == PaymentTerms.OTHER:
        need(f.payment_terms_other, "payment_terms_other", "Please describe the payment terms.")
    else:
        f.payment_terms_other = None
    methods = []
    for m in f.payment_methods or []:
        v = _choice(m, PaymentMethod, "payment_methods", "payment method")
        if v not in methods:
            methods.append(v)
    f.payment_methods = methods
    need(methods, "payment_methods", "Please choose at least one payment method.")
    return f


# ------------------------------------------------------------------ what the buyer can do now
def renew_open(status: str, expires: datetime | None, now: datetime) -> bool:
    return status in RENEWABLE


def actions(status: str, expires: datetime | None, now: datetime, buyer_verified: bool) -> list[str]:
    """The buttons for the buyer (the API checks the same rules again)."""
    if not buyer_verified:
        return []
    s = S(status)
    out = []
    if s in EDITABLE:
        out.append("edit")
    if s in SUBMITTABLE:
        out.append("submit")
    if s == S.ACTIVE:
        out.append("pause")
    if s == S.PAUSED and (expires is None or expires > now):
        out.append("resume")
    if s in CANCELLABLE:
        out.append("cancel")
    if renew_open(status, expires, now):
        out.append("renew")
    return out


def expiring_soon(status: str, expires: datetime | None, now: datetime) -> bool:
    """Show the Renew button prominently: active / paused, ending within RENEW_WINDOW_DAYS."""
    return status in (S.ACTIVE, S.PAUSED) and expires is not None and now < expires <= now + timedelta(days=RENEW_WINDOW_DAYS)
