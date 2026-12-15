"""Per-country facts (config/countries.yaml): currency, time zone, phone, buyer tax ID, farmer registration texts.

The one place country facts live; ezina-core, ezina-connect and (through ezina-core) ezina-console read them from
here (money is formatted by ezina-core's app/buying/views.money). Pure, no I/O besides reading the file once. `ConfigError` names the problem when the file is malformed."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

CONFIG_PATH = Path(__file__).resolve().parent / "config" / "countries.yaml"


class ConfigError(ValueError):
    """config/countries.yaml is malformed."""


@dataclass(frozen=True)
class Currency:
    code: str
    symbol: str
    decimals: int = 2


@dataclass(frozen=True)
class BuyerRules:
    tax_id_label: str = "Tax ID"
    tax_id_pattern: str | None = None
    tax_id_hint: str | None = None
    tax_id_error: str | None = None
    registration_label: str = "Company registration number"


@dataclass(frozen=True)
class FarmerProfile:
    country: str  # the country these settings belong to
    id_country: str
    address_parts: str
    address_example: str
    admin_word: str
    bag_kg_example: int
    bag_kg_button: int | None
    cooperative_label: str
    legal_structures: tuple[tuple[str, str], ...]  # empty: ezina-connect's per-farmer-type lists
    registration_hint: str


@dataclass(frozen=True)
class Country:
    code: str
    name: str
    calling_code: str
    phone_example: str
    currency: Currency
    timezone: str
    languages: tuple[str, ...]
    admin_levels: tuple[str, ...]
    buyer: BuyerRules
    farmer: FarmerProfile | None = None
    national_digits: int | None = None
    pilot: bool = False
    sort_order: int = 0


@dataclass(frozen=True)
class Config:
    countries: tuple[Country, ...]
    default: str
    farmer_fallback: str
    by_code: dict[str, Country] = field(default_factory=dict)


def _bad(msg: str) -> ConfigError:
    return ConfigError(f"countries.yaml: {msg}")


def parse(raw: dict) -> Config:
    if not isinstance(raw, dict) or not isinstance(raw.get("countries"), list) or not raw["countries"]:
        raise _bad("needs a non-empty 'countries' list")
    out: list[Country] = []
    for i, c in enumerate(raw["countries"]):
        code = str(c.get("code") or "").upper()
        if not re.fullmatch(r"[A-Z]{2}", code):
            raise _bad(f"country #{i + 1}: 'code' must be two letters")
        try:
            cur = c["currency"]
            currency = Currency(str(cur["code"]).upper(), str(cur["symbol"]), int(cur.get("decimals", 2)))
            ZoneInfo(c["timezone"])
            buyer = BuyerRules(**(c.get("buyer") or {}))
            if buyer.tax_id_pattern:
                re.compile(buyer.tax_id_pattern)
            f = c.get("farmer")
            farmer = None if not f else FarmerProfile(
                country=code, id_country=str(f["id_country"]).upper(), address_parts=f["address_parts"],
                address_example=f["address_example"], admin_word=f["admin_word"],
                bag_kg_example=int(f["bag_kg_example"]), bag_kg_button=f.get("bag_kg_button"),
                cooperative_label=f["cooperative_label"],
                legal_structures=tuple((s["code"], s["label"]) for s in f.get("legal_structures") or ()),
                registration_hint=f["registration_hint"])
            out.append(Country(
                code=code, name=c["name"], calling_code=str(c["calling_code"]), phone_example=c["phone_example"],
                currency=currency, timezone=c["timezone"], languages=tuple(c.get("languages") or ("en",)),
                admin_levels=tuple(c.get("admin_levels") or ()), buyer=buyer, farmer=farmer,
                national_digits=c.get("national_digits"), pilot=bool(c.get("pilot")), sort_order=i))
        except ConfigError:
            raise
        except Exception as e:  # missing key, bad value, unknown time zone, bad regex
            raise _bad(f"{code}: {type(e).__name__}: {e}") from e
    by_code = {c.code: c for c in out}
    if len(by_code) != len(out):
        raise _bad("a country code appears twice")
    default, fallback = str(raw.get("default") or "").upper(), str(raw.get("farmer_fallback") or "").upper()
    if default not in by_code:
        raise _bad("'default' must be one of the countries")
    if fallback not in by_code or by_code[fallback].farmer is None:
        raise _bad("'farmer_fallback' must be a country with farmer settings")
    return Config(tuple(out), default, fallback, by_code)


@lru_cache(maxsize=1)
def _config() -> Config:
    try:
        raw = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as e:
        raise _bad(f"cannot read: {e}") from e
    return parse(raw)


def validate_config() -> None:
    """Called at startup: raises ConfigError with a clear message when countries.yaml is malformed."""
    _config()


def all_countries() -> list[Country]:
    """Every country, in display order (the default, Zambia, first)."""
    return list(_config().countries)


def get(code: str | None) -> Country | None:
    return _config().by_code.get((code or "").upper())


def default() -> Country:
    cfg = _config()
    return cfg.by_code[cfg.default]


def farmer_profile(country: str | None) -> FarmerProfile:
    """WhatsApp registration settings for a farmer's (phone) country; others get the fallback country's."""
    cfg = _config()
    c = cfg.by_code.get((country or "").upper())
    return c.farmer if c and c.farmer else cfg.by_code[cfg.farmer_fallback].farmer  # type: ignore[return-value]


def check_tax_id(country: str | None, value: str) -> str | None:
    """An error message when the country has a tax ID format and `value` doesn't match it, else None."""
    c = get(country)
    if not c or not c.buyer.tax_id_pattern:
        return None
    v = re.sub(r"[\s-]", "", value or "")
    if re.fullmatch(c.buyer.tax_id_pattern, v):
        return None
    return c.buyer.tax_id_error or f"Please enter a valid {c.buyer.tax_id_label}."


def check_phone(e164: str) -> str | None:
    """An error message when the number's country has a fixed length and the number doesn't have it, else None."""
    digits = re.sub(r"\D", "", e164 or "")
    for c in all_countries():
        if c.national_digits and digits.startswith(c.calling_code):
            if len(digits) - len(c.calling_code) != c.national_digits:
                return (f"{c.name} numbers have {c.national_digits} digits after +{c.calling_code}, "
                        f"for example {c.phone_example}.")
    return None
