"""Python-side validation of every answer before it is kept. Pure functions; raise ValidationFailure."""
from __future__ import annotations

import calendar
import re
import unicodedata
from datetime import date

from app.workflows import units
from ezina_domain import countries


class ValidationFailure(Exception):
    def __init__(self, field: str, message: str):
        super().__init__(message)
        self.field = field
        self.message = message  # shown to the farmer


def _clean(value: str | None) -> str:
    return re.sub(r"\s+", " ", (value or "").strip())


def _has_letter(v: str) -> bool:
    return any(unicodedata.category(c).startswith("L") for c in v)


def validate_name(value: str | None) -> str:
    """Trimmed, at least 2 characters, not only numbers / emoji / symbols."""
    v = _clean(value)
    if len(v) < 2 or len(v) > 100 or not _has_letter(v):
        raise ValidationFailure("full_name", "Please type your full name (letters, at least 2 characters).")
    if re.search(r"[<>{}\[\]/\\@]", v):
        raise ValidationFailure("full_name", "Please type your full name using letters only.")
    return v


def validate_text(value: str | None, *, field: str, label: str, min_len: int = 2, max_len: int = 200) -> str:
    """Free text that must contain at least one letter (county, village, organisation name, role...)."""
    v = _clean(value)
    if len(v) < min_len or len(v) > max_len or not _has_letter(v):
        raise ValidationFailure(field, f"Please type the {label} (at least {min_len} letters).")
    return v


ADDRESS_MIN_LEN = 5


def validate_address(value: str | None, country: str | None = None) -> str:
    """The farmer's address as typed (village/town, area, county or district): trimmed, at least 5 characters, with
    a letter. The example is the farmer's country's (ezina_domain countries.yaml)."""
    v = _clean(value)
    if len(v) < ADDRESS_MIN_LEN or len(v) > 300 or not _has_letter(v):
        p = countries.farmer_profile(country)
        raise ValidationFailure(
            "address", f"Please type your address with your village or town, area and {p.admin_word}. "
                       f"For example: _{p.address_example}_")
    return v


def validate_registration_number(value: str | None) -> str:
    v = _clean(value)
    if not (2 <= len(v) <= 100) or not re.search(r"[A-Za-z0-9]", v):
        raise ValidationFailure("registration_number", "Please type the registration number, or tap Skip.")
    return v


def parse_number(text: str | None) -> float | None:
    """The first number in the text ("5", "2.5", "1,200", "about 3"), or None."""
    m = re.search(r"-?(?:\d[\d,]*(?:\.\d+)?|\.\d+)", text or "")  # a typed minus is kept (and refused)
    if not m:
        return None
    try:
        return float(m.group(0).replace(",", ""))
    except ValueError:
        return None


def parse_amount(text: str | None) -> tuple[float | None, str | None]:
    """(number, the word right after it) from "5 acres", "20 bags", "1.5t"."""
    m = re.search(r"(-?(?:\d[\d,]*(?:\.\d+)?|\.\d+))\s*([A-Za-z]+)?", text or "")
    if not m:
        return None, None
    try:
        num = float(m.group(1).replace(",", ""))
    except ValueError:
        return None, None
    return num, (m.group(2) or None)


def validate_positive(value: float | None, *, field: str, message: str, maximum: float | None = None) -> float:
    if value is None or value <= 0 or (maximum is not None and value > maximum):
        raise ValidationFailure(field, message)
    return value


def validate_member_count(text: str | None) -> int:
    v = _clean(text)
    if not re.fullmatch(r"\d[\d,]*", v):
        raise ValidationFailure("member_count", "Please type the number of members as a number, for example *25*.")
    n = int(v.replace(",", ""))
    if n < 1 or n > 1_000_000:
        raise ValidationFailure("member_count", "Please type the number of members as a number, for example *25*.")
    return n


def validate_area(value: float | None, unit: str | None) -> tuple[float, str, float]:
    """(value, unit, hectares). Greater than 0 and plausible (at most 100,000 ha)."""
    num = validate_positive(value, field="area_value", message="Please type the area as a number greater than 0, for example *2.5*.")
    if unit not in units.AREA_UNITS:
        raise ValidationFailure("area_unit", "Please choose Acres or Hectares.")
    ha = units.to_hectares(num, unit)
    if ha > 100_000:
        raise ValidationFailure("area_value", "That area looks too large. Please check the number and type it again.")
    return num, unit, ha


def validate_lat_lon(lat: float | None, lon: float | None) -> tuple[float, float]:
    if lat is None or lon is None or not (-90 <= lat <= 90) or not (-180 <= lon <= 180):
        raise ValidationFailure("location", "That location didn't look right. Please share it again.")
    return float(lat), float(lon)


# ------------------------------------------------------------------ months
_MONTHS = {name.lower(): i for i, name in enumerate(calendar.month_name) if name}
_MONTHS.update({name.lower(): i for i, name in enumerate(calendar.month_abbr) if name})
_MONTHS["sept"] = 9


def month_start(d: date) -> date:
    return d.replace(day=1)


def add_months(d: date, n: int) -> date:
    y, m = divmod(d.month - 1 + n, 12)
    return date(d.year + y, m + 1, 1)


def months_between(a: date, b: date) -> int:
    """Whole months from a to b (b later is positive)."""
    return (b.year - a.year) * 12 + (b.month - a.month)


def parse_month(text: str | None, today: date, *, prefer_future: bool = False) -> date | None:
    """Month + year from "Mar 2026", "March 26", "03/2026", "3-26", "2026-03". Month only ("March"): the nearest
    past-or-current one, or (prefer_future) the nearest current-or-future one. None when not understood."""
    t = _clean(text).lower().replace(",", " ")
    if not t:
        return None
    year = month = None
    m = re.fullmatch(r"(\d{4})[-/.](\d{1,2})", t)
    if m:
        year, month = int(m.group(1)), int(m.group(2))
    m = m or re.fullmatch(r"(\d{1,2})[-/.](\d{2}|\d{4})", t)
    if m and month is None:
        month, year = int(m.group(1)), int(m.group(2))
    if month is None:
        m = re.fullmatch(r"([a-z]+)\.?\s*(\d{2}|\d{4})?", t)
        if not m or m.group(1) not in _MONTHS:
            return None
        month = _MONTHS[m.group(1)]
        year = int(m.group(2)) if m.group(2) else None
    if year is not None and year < 100:
        year += 2000
    if not (1 <= month <= 12):
        return None
    cur = month_start(today)
    if year is None:
        year = cur.year
        guess = date(year, month, 1)
        if prefer_future and guess < cur:
            guess = date(year + 1, month, 1)
        elif not prefer_future and guess > cur:
            guess = date(year - 1, month, 1)
        return guess
    if not (2000 <= year <= 2100):
        return None
    return date(year, month, 1)


PLANTING_MAX_FUTURE_MONTHS = 12
PLANTING_WARN_PAST_MONTHS = 24
HARVEST_MAX_AFTER_PLANTING_MONTHS = 60


def validate_planting_month(month: date, today: date) -> bool:
    """Raises when more than 12 months in the future. Returns True when it needs a warning (over 24 months ago)."""
    cur = month_start(today)
    if months_between(cur, month) > PLANTING_MAX_FUTURE_MONTHS:
        raise ValidationFailure("planting_month", "The planting month can't be more than 12 months from now. Please choose another month.")
    return months_between(month, cur) > PLANTING_WARN_PAST_MONTHS


def validate_harvest_month(month: date, planting: date) -> date:
    if month < planting:
        raise ValidationFailure("harvest_month", "The harvest month must be the same as or after the planting month. Please choose another month.")
    if months_between(planting, month) > HARVEST_MAX_AFTER_PLANTING_MONTHS:
        raise ValidationFailure("harvest_month", "That harvest month is too far after planting. Please check and choose another month.")
    return month


def month_label(d: date | None) -> str:
    return d.strftime("%b %Y") if d else ""
