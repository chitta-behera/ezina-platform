"""Unit conversions for crop registration. Raw values are always stored too; these give the normalised ones."""
from __future__ import annotations

HECTARES_PER_ACRE = 0.40468564224
KG_PER_TONNE = 1000.0

AREA_UNITS = ("acre", "hectare")
QTY_UNITS = ("kg", "bag", "tonne")

AREA_LABEL = {"acre": "acres", "hectare": "hectares"}
QTY_LABEL = {"kg": "kg", "bag": "bags", "tonne": "tonnes"}

_AREA_WORDS = {
    "acre": "acre", "acres": "acre", "ac": "acre",
    "hectare": "hectare", "hectares": "hectare", "ha": "hectare", "hect": "hectare",
}
_QTY_WORDS = {
    "kg": "kg", "kgs": "kg", "kilo": "kg", "kilos": "kg", "kilogram": "kg", "kilograms": "kg",
    "bag": "bag", "bags": "bag", "sack": "bag", "sacks": "bag",
    "tonne": "tonne", "tonnes": "tonne", "ton": "tonne", "tons": "tonne", "t": "tonne",
}


def area_unit_from_text(text: str | None) -> str | None:
    return _AREA_WORDS.get((text or "").strip().lower().rstrip("."))


def qty_unit_from_text(text: str | None) -> str | None:
    return _QTY_WORDS.get((text or "").strip().lower().rstrip("."))


def to_hectares(value: float, unit: str) -> float:
    if unit == "hectare":
        return round(value, 6)
    if unit == "acre":
        return round(value * HECTARES_PER_ACRE, 6)
    raise ValueError(f"unknown area unit {unit!r}")


def hectares_to_acres(hectares: float) -> float:
    return round(hectares / HECTARES_PER_ACRE, 6)


def to_kg(value: float, unit: str, kg_per_bag: float | None = None) -> float:
    if unit == "kg":
        return round(value, 3)
    if unit == "tonne":
        return round(value * KG_PER_TONNE, 3)
    if unit == "bag":
        if not kg_per_bag or kg_per_bag <= 0:
            raise ValueError("kg_per_bag is required for bags")
        return round(value * kg_per_bag, 3)
    raise ValueError(f"unknown quantity unit {unit!r}")


def fmt_number(value: float | None) -> str:
    if value is None:
        return ""
    return f"{value:,.2f}".rstrip("0").rstrip(".") if value % 1 else f"{value:,.0f}"
