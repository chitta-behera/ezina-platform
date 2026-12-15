"""Pure resolution of places to admin areas (no database: build an `AreaIndex` from rows).

- `match_text(text, country)`: a place the user typed ("Njoro", "Nakuru County", "Eldoret") → the area.
  Exact name / alias match first; when a county and a sub-county share a name (Kiambu, Makueni, Vihiga) the county
  wins.
- `find_in(text, country)`: the most specific area named anywhere in a longer text (a farmer's address).
- `nearest(lat, lng, country)`: the closest level-1 area centre (within `max_km`).
"""
from __future__ import annotations

import csv
import math
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data" / "admin_areas.csv"
_SUFFIX = re.compile(r"\b(county|sub[\s-]?county|district|town(ship)?|state|constituency|municipality)\b")


@dataclass(frozen=True)
class Area:
    id: str
    country: str
    level: int
    kind: str
    parent_id: str | None
    name: str
    aliases: tuple[str, ...] = ()
    lat: float | None = None
    lng: float | None = None


def norm(text: str | None) -> str:
    t = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()
    t = re.sub(r"[’'`.]", "", t)
    t = re.sub(r"[^a-z0-9]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    p = math.pi / 180
    a = (math.sin((lat2 - lat1) * p / 2) ** 2
         + math.cos(lat1 * p) * math.cos(lat2 * p) * math.sin((lng2 - lng1) * p / 2) ** 2)
    return 12742 * math.asin(math.sqrt(a))


def load_csv(path: Path = DATA) -> list[Area]:
    out = []
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            out.append(Area(r["id"], r["country"], int(r["level"]), r["kind"], r["parent_id"] or None, r["name"],
                            tuple(a for a in r["aliases"].split("|") if a),
                            float(r["lat"]) if r["lat"] else None, float(r["lng"]) if r["lng"] else None))
    return out


@dataclass
class AreaIndex:
    areas: dict[str, Area] = field(default_factory=dict)
    _names: dict[tuple[str, str], list[Area]] = field(default_factory=dict)

    @classmethod
    def build(cls, areas) -> "AreaIndex":
        ix = cls()
        for a in areas:
            a = a if isinstance(a, Area) else Area(a.id, a.country, a.level, a.kind, a.parent_id, a.name,
                                                   tuple(a.aliases or ()), a.lat, a.lng)
            ix.areas[a.id] = a
            for n in {norm(a.name), _SUFFIX.sub("", norm(a.name)).strip(), *(norm(x) for x in a.aliases)}:
                if n:
                    ix._names.setdefault((a.country, n), []).append(a)
        return ix

    def get(self, area_id: str | None) -> Area | None:
        return self.areas.get(area_id) if area_id else None

    def parent(self, a: Area | None) -> Area | None:
        return self.get(a.parent_id) if a else None

    def county_of(self, a: Area | None) -> Area | None:
        """The level-1 area (itself, or its parent)."""
        return a if a is None or a.level == 1 else self.parent(a)

    def centre(self, a: Area | None) -> tuple[float, float] | None:
        """The area's centre, or its parent's when it has none."""
        while a is not None:
            if a.lat is not None and a.lng is not None:
                return a.lat, a.lng
            a = self.parent(a)
        return None

    def _pick(self, found: list[Area]) -> Area:
        return sorted(found, key=lambda a: (a.level, a.id))[0]  # a county beats a sub-county of the same name

    def match_text(self, text: str | None, country: str | None) -> Area | None:
        if not country:
            return None
        n = norm(text)
        base = _SUFFIX.sub("", n).strip()
        # Zambian provinces are stored as "Central Province" (a bare "Central" would be found inside any address):
        # typed on its own, "Central" still means the province
        for key in (n, base, f"{base} province" if base else ""):
            if key and (found := self._names.get((country, key))):
                return self._pick(found)
        return None

    def find_in(self, text: str | None, country: str | None) -> Area | None:
        """The most specific area named in a longer text, e.g. "Plot 4, Njoro, Nakuru County" → Njoro."""
        if not country or not text:
            return None
        if (exact := self.match_text(text, country)) is not None:
            return exact
        hay = f" {norm(text)} "
        found = {name: areas for (c, name), areas in self._names.items() if c == country and f" {name} " in hay}
        if not found:
            return None

        def standalone(n: str) -> bool:  # "lusaka" inside "lusaka province" is not a separate place
            h = hay
            for m in sorted(found, key=len, reverse=True):
                if len(m) > len(n) and f" {n} " in f" {m} ":
                    h = h.replace(f" {m} ", " | ")
            return f" {n} " in h

        hits = list({a.id: a for name, areas in found.items() if standalone(name) for a in areas}.values())
        # prefer a sub-county (more specific); among equals, the longest name (Kitui Central over Kitui)
        best_len = {a.id: max(len(n) for n in [norm(a.name), *(norm(x) for x in a.aliases)] if f" {n} " in hay)
                    for a in hits}
        subs = [a for a in hits if a.level == 2]
        # a sub-county counts only when its county is not contradicted by another county in the text
        counties = {a.id for a in hits if a.level == 1}
        subs = [a for a in subs if not counties or a.parent_id in counties]
        pool = subs or hits
        return sorted(pool, key=lambda a: (-best_len[a.id], a.level, a.id))[0]

    def nearest(self, lat: float | None, lng: float | None, country: str | None, max_km: float = 120.0) -> Area | None:
        if lat is None or lng is None:
            return None
        best, dist = None, max_km
        for a in self.areas.values():
            if a.level != 1 or (country and a.country != country) or a.lat is None:
                continue
            d = km(lat, lng, a.lat, a.lng)
            if d <= dist:
                best, dist = a, d
        return best


_default: AreaIndex | None = None


def default_index() -> AreaIndex:
    """The seed file as an index (for code without a database session, e.g. the migration)."""
    global _default
    if _default is None:
        _default = AreaIndex.build(load_csv())
    return _default
