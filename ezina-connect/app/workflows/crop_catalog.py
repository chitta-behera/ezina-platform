"""Crop master list (config/crops.yaml): loading, validation and matching a typed crop name. Pure, no I/O besides
reading the YAML file once."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import yaml
from rapidfuzz import fuzz

CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "crops.yaml"
VARIETY_TYPES = ("hybrid", "improved", "local")
MATCH_MIN_SCORE = 70  # below this a crop is not offered
MAX_CANDIDATES = 3  # WhatsApp allows 3 buttons


class CatalogError(ValueError):
    """config/crops.yaml is malformed."""


@dataclass(frozen=True)
class Variety:
    id: str
    name: str
    type: str | None
    aliases: tuple[str, ...] = ()


@dataclass(frozen=True)
class CropEntry:
    id: str
    names: dict[str, str]
    aliases: tuple[str, ...]
    sort_order: int
    varieties: tuple[Variety, ...] = field(default_factory=tuple)

    def name(self, lang: str | None = "en") -> str:
        return self.names.get((lang or "en").lower()) or self.names["en"]


def _bad(msg: str) -> CatalogError:
    return CatalogError(f"crops.yaml: {msg}")


def parse(raw: object) -> list[CropEntry]:
    if not isinstance(raw, dict) or not isinstance(raw.get("crops"), list):
        raise _bad("a top-level 'crops' list is required")
    out: list[CropEntry] = []
    seen: set[str] = set()
    for i, c in enumerate(raw["crops"]):
        if not isinstance(c, dict) or not isinstance(c.get("id"), str) or not re.fullmatch(r"[a-z0-9_]{1,50}", c["id"]):
            raise _bad(f"entry {i}: 'id' must be a lowercase slug (a-z, 0-9, _)")
        cid = c["id"]
        if cid in seen:
            raise _bad(f"duplicate id '{cid}'")
        seen.add(cid)
        names = c.get("names")
        if not isinstance(names, dict) or not isinstance(names.get("en"), str) or not names["en"].strip():
            raise _bad(f"{cid}: 'names' needs an 'en' entry")
        varieties = []
        for v in c.get("varieties") or []:
            if not isinstance(v, dict) or not isinstance(v.get("id"), str) or not isinstance(v.get("name"), str):
                raise _bad(f"{cid}: every variety needs an 'id' and a 'name'")
            if v.get("type") is not None and v["type"] not in VARIETY_TYPES:
                raise _bad(f"{cid}/{v['id']}: 'type' must be one of {', '.join(VARIETY_TYPES)}")
            varieties.append(Variety(v["id"], v["name"], v.get("type"), tuple(v.get("aliases") or ())))
        out.append(CropEntry(cid, dict(names), tuple(c.get("aliases") or ()), i, tuple(varieties)))
    if not out:
        raise _bad("the crop list is empty")
    return out


@lru_cache
def load() -> tuple[CropEntry, ...]:
    try:
        raw = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8"))
    except yaml.YAMLError as e:
        raise _bad(f"not valid YAML ({e})") from e
    return tuple(parse(raw))


def validate_config() -> None:
    load()


def get(crop_id: str | None) -> CropEntry | None:
    return next((c for c in load() if c.id == crop_id), None)


def display_name(crop_id: str | None, lang: str = "en") -> str:
    c = get(crop_id)
    return c.name(lang) if c else (crop_id or "")


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9 ]", "", re.sub(r"\s+", " ", (text or "").lower())).strip()


def exact_match(text: str, lang: str = "en", catalog: tuple[CropEntry, ...] | None = None) -> str | None:
    """The crop whose name or alias is exactly the typed text (ignoring case and punctuation), else None."""
    q = _norm(text)
    for c in catalog if catalog is not None else load():
        if q and q in {_norm(c.name(lang)), _norm(c.names["en"]), *(_norm(a) for a in c.aliases)}:
            return c.id
    return None


def match(text: str, lang: str = "en", catalog: tuple[CropEntry, ...] | None = None) -> list[str]:
    """Best crop ids for a typed name (most likely first, at most 3). An exact name or alias match comes alone."""
    q = _norm(text)
    if not q:
        return []
    crops = catalog if catalog is not None else load()
    scored: list[tuple[float, int, str]] = []
    for c in crops:
        terms = [_norm(c.name(lang)), _norm(c.names["en"]), *(_norm(a) for a in c.aliases)]
        if q in terms:
            return [c.id]
        best = max(max(fuzz.WRatio(q, t), fuzz.ratio(q, t)) for t in terms if t)
        if best >= MATCH_MIN_SCORE:
            scored.append((best, -c.sort_order, c.id))
    scored.sort(reverse=True)
    return [cid for _, _, cid in scored[:MAX_CANDIDATES]]


def match_variety(crop_id: str | None, text: str) -> Variety | None:
    """A listed variety of this crop that the typed text names (exact or a very close spelling), else None."""
    c = get(crop_id)
    q = _norm(text)
    if not c or not q:
        return None
    for v in c.varieties:
        terms = [_norm(v.name), *(_norm(a) for a in v.aliases)]
        if q in terms or max(fuzz.ratio(q, t) for t in terms if t) >= 92:
            return v
    return None
