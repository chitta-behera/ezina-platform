"""Pure matching rules: hard rules, the 0–100 score, reasons and flags. No database; the engine builds the inputs.

Hard rules (the pair is skipped when one fails): same crop (and country), variety (a specific variety must match;
an unknown / other farmer variety passes with the flag `variety_unconfirmed`), timing (harvest month overlaps the
delivery period ± tolerance), quantity for sale > 0.
Score: weighted parts (weights from config) — location, timing, quantity, variety certainty, grade — each a fraction
0–1, scaled so the weights' sum is 100.
"""
from __future__ import annotations

import calendar
from dataclasses import dataclass, field
from datetime import date

from app.geo.resolve import Area, AreaIndex, km, norm
from app.matching.config import Config

PARTIAL, LOW = 0.6, 0.1
FLAG_LABELS = {
    "variety_unconfirmed": "Variety not confirmed",
    "partial_quantity": "Partial quantity",
    "exceeds_max": "More than the maximum",
    "grade_to_confirm": "Grade to confirm",
    "location_unconfirmed": "Location not confirmed",
}


@dataclass
class CropSide:
    id: object
    crop_id: str
    country: str | None
    harvest_month: date
    sale_qty_kg: float
    variety_id: str | None = None
    variety_name: str | None = None
    variety_other_text: str | None = None
    variety_unknown: bool = False
    area: Area | None = None  # resolved farm location
    point: tuple[float, float] | None = None  # the field's pin, else the farmer's address pin
    address_text: str | None = None
    version: int = 1


@dataclass
class RequestSide:
    id: object
    crop_id: str
    country: str
    start: date
    end: date
    min_kg: float
    max_kg: float
    recurring: bool = False
    per: str = ""  # " per week" / " per month"
    variety_any: bool = False
    variety_id: str | None = None
    variety_name: str | None = None
    variety_other_text: str | None = None
    grade_code: str | None = None
    grade_label: str | None = None
    areas: list[tuple[str, Area | None]] = field(default_factory=list)  # (typed text, resolved area)
    version: int = 1


@dataclass
class Evaluation:
    score: int
    breakdown: dict
    reasons: list[str]
    flags: list[str]


@dataclass
class Skip:
    rule: str
    reason: str


def month_label(d: date) -> str:
    return d.strftime("%b %Y")


def qty(kg: float) -> str:
    if kg >= 1000:
        t = kg / 1000
        return f"{t:.1f}".rstrip("0").rstrip(".") + " t"
    return f"{kg:.0f} kg"


def month_end(d: date) -> date:
    return d.replace(day=calendar.monthrange(d.year, d.month)[1])


def _kind(a: Area) -> str:
    return a.kind.replace("_", "-")


def _named(a: Area) -> str:
    """"Nakuru county", but "Lusaka Province" (Zambian province names already say it)."""
    return a.name if a.name.lower().endswith(a.kind.replace("_", " ")) else f"{a.name} {_kind(a)}"


# ------------------------------------------------------------------ parts
def variety(c: CropSide, r: RequestSide) -> tuple[float, str, list[str]] | Skip:
    if r.variety_any:
        return 1.0, "Buyer accepts any variety", []
    farmer_unconfirmed = c.variety_unknown or (c.variety_id is None)
    if r.variety_id:
        if c.variety_id == r.variety_id:
            return 1.0, f"Variety {r.variety_name or r.variety_id} matches", []
        if farmer_unconfirmed:
            what = f"'{c.variety_other_text}'" if c.variety_other_text else "unknown"
            return 0.5, f"Variety to confirm (buyer wants {r.variety_name or r.variety_id}; farmer: {what})", \
                ["variety_unconfirmed"]
        return Skip("variety", f"Different variety ({c.variety_name or c.variety_id})")
    # the buyer typed another variety: compare names; otherwise it can't be confirmed
    wanted = norm(r.variety_other_text)
    if wanted and wanted in {norm(c.variety_other_text), norm(c.variety_name)}:
        return 1.0, f"Variety {r.variety_other_text} matches", []
    return 0.5, f"Variety to confirm (buyer wants {r.variety_other_text or 'a specific variety'})", ["variety_unconfirmed"]


def timing(c: CropSide, r: RequestSide, tolerance_days: int) -> tuple[float, str] | Skip:
    hs, he = c.harvest_month, month_end(c.harvest_month)
    period = "buying period" if r.recurring else "delivery window"
    if hs <= r.end and he >= r.start:
        return 1.0, f"Harvest {month_label(hs)} inside the {period}"
    gap = (r.start - he).days if he < r.start else (hs - r.end).days
    if gap <= tolerance_days:
        return 0.5, f"Harvest {month_label(hs)} within {gap} days of the {period}"
    return Skip("timing", f"Harvest {month_label(hs)} is {gap} days from the {period}")


def quantity(c: CropSide, r: RequestSide) -> tuple[float, str, list[str]] | Skip:
    if not c.sale_qty_kg or c.sale_qty_kg <= 0:
        return Skip("quantity", "Nothing for sale")
    wants = f"{qty(r.min_kg)}–{qty(r.max_kg)}{r.per}"
    if c.sale_qty_kg < r.min_kg:
        share = c.sale_qty_kg / r.min_kg
        return share, f"Covers {qty(c.sale_qty_kg)} of {qty(r.min_kg)} minimum{r.per}", ["partial_quantity"]
    if c.sale_qty_kg > r.max_kg:
        return 1.0, f"Has {qty(c.sale_qty_kg)}; buyer wants up to {qty(r.max_kg)}{r.per}", ["exceeds_max"]
    return 1.0, f"Has {qty(c.sale_qty_kg)} (buyer wants {wants})", []


def location(c: CropSide, r: RequestSide, ix: AreaIndex, limit_km: float) -> tuple[float, str, list[str]]:
    best: tuple[float, str] = (LOW, "")
    farm = c.area
    farm_county = ix.county_of(farm)
    point = c.point or ix.centre(farm)
    for text, ba in r.areas:
        cand: tuple[float, str] | None = None
        if ba is None:
            if c.address_text and norm(text) and f" {norm(text)} " in f" {norm(c.address_text)} ":
                cand = (1.0, f"Same place ({text})")
        elif farm is not None and farm.id == ba.id:
            cand = (1.0, f"Same {_kind(ba)} ({ba.name})")
        elif farm is not None and farm.parent_id == ba.id:
            cand = (1.0, f"In {_named(ba)} ({farm.name})")
        elif farm_county is not None and ba.level == 2 and farm_county.id == ba.parent_id:
            cand = (PARTIAL, f"Same {_kind(farm_county)} ({farm_county.name}), near {ba.name}")
        if cand is None and point is not None and (centre := ix.centre(ba)) is not None:
            d = km(point[0], point[1], centre[0], centre[1])
            if d <= limit_km:
                cand = (PARTIAL, f"About {d:.0f} km from {ba.name}")
        if cand and cand[0] > best[0]:
            best = cand
    if best[1]:
        return best[0], best[1], []
    if farm is None and point is None:
        return LOW, "Farm location not known", ["location_unconfirmed"]
    where = farm.name if farm else "the farm"
    return LOW, f"{where} is outside the buyer's sourcing areas", []


def grade(r: RequestSide) -> tuple[float, str, list[str]]:
    if not r.grade_code or r.grade_code == "any":
        return 1.0, "Buyer accepts any grade", []
    return 0.5, f"Grade to be confirmed at harvest (buyer wants {r.grade_label or r.grade_code})", ["grade_to_confirm"]


# ------------------------------------------------------------------ all together
def evaluate(c: CropSide, r: RequestSide, cfg: Config, ix: AreaIndex) -> Evaluation | Skip:
    if c.crop_id != r.crop_id:
        return Skip("crop", "Different crop")
    if c.country and r.country and c.country != r.country:
        return Skip("country", "Different country")
    v = variety(c, r)
    if isinstance(v, Skip):
        return v
    t = timing(c, r, cfg.timing_tolerance_days)
    if isinstance(t, Skip):
        return t
    q = quantity(c, r)
    if isinstance(q, Skip):
        return q
    loc = location(c, r, ix, cfg.distance_limit_km)
    g = grade(r)
    parts = {"location": loc, "timing": (t[0], t[1], []), "quantity": q, "variety": v, "grade": g}
    weights = cfg.weights
    total = sum(weights.values()) or 1
    breakdown, reasons, flags = {}, [], []
    points_sum = 0.0
    for name in ("location", "timing", "quantity", "variety", "grade"):
        frac, reason, fl = parts[name]
        frac = max(0.0, min(1.0, frac))
        pts = weights[name] * 100 / total * frac
        points_sum += pts
        breakdown[name] = {"weight": weights[name], "fraction": round(frac, 3), "points": round(pts, 1),
                           "reason": reason}
        reasons.append(reason)
        flags.extend(fl)
    return Evaluation(int(round(points_sum)), breakdown, reasons, sorted(set(flags)))


def request_period(frequency: str | None, d_from: date | None, d_to: date | None, start: date | None,
                   end: date | None) -> tuple[date, date] | None:
    if frequency == "one_time":
        return (d_from, d_to or d_from) if d_from else None
    return (start, end) if start and end else None

