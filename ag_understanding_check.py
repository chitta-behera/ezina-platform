"""
Ezina farm check with Google's Agricultural Understanding API.

From a farmer's WhatsApp pin it finds the field the pin falls in and returns:
  - the field boundary (GeoJSON polygon) and area
  - Google's model confidence that it's a field
  - in-season crop predictions (top 3 crops + confidence) and season dates
and compares them with what the farmer claimed (crop, area, volume).

Standard library only (python-dotenv optional), so it runs on Windows without extra DLLs.

Setup:
  1. Google Cloud Console -> APIs & Services -> Library -> "Agricultural Understanding API" -> Enable
     (or: gcloud services enable agriculturalunderstanding.googleapis.com)
  2. APIs & Services -> Credentials -> Create credentials -> API key
     (restrict the key to the Agricultural Understanding API)
  3. Submit Google's allowlisting request form and wait for the quota confirmation email.
  4. Add to .env next to this script:
        AG_UNDERSTANDING_API_KEY=...

Run:
  python ag_understanding_check.py --lat -24.4167 --lon 25.5333
  python ag_understanding_check.py --lat -24.4167 --lon 25.5333 --crop maize --claimed-ha 1.5 --volume-kg 4500
  python ag_understanding_check.py --lat -24.4167 --lon 25.5333 --save-geojson field.geojson
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

try:  # optional, pure Python
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).with_name(".env"))
except ImportError:
    pass

BASE_URL = "https://agriculturalunderstanding.googleapis.com/v1"
NEAREST_FIELD_MAX_M = 100      # if the pin isn't inside any field, accept the nearest field within this distance
MIN_FIELD_CONFIDENCE = 0.5     # below this, flag the boundary as low confidence

YIELD_T_PER_HA = {
    "maize": (0.5, 6.0), "sorghum": (0.4, 4.0), "beans": (0.3, 2.5), "groundnut": (0.4, 3.0),
    "tomato": (8.0, 45.0), "onion": (8.0, 35.0), "cabbage": (15.0, 50.0), "potato": (8.0, 35.0),
}

# Farmers and the model may name crops differently; map common synonyms.
CROP_SYNONYMS = {
    "corn": "maize", "mealies": "maize", "mielies": "maize", "peanut": "groundnut",
    "tomatoes": "tomato", "onions": "onion", "potatoes": "potato",
}


# --------------------------------------------------------------------------
# API calls
# --------------------------------------------------------------------------
def _api_key() -> str:
    return "AIzaSyBo9SZsGevbJp762DdLNb7AWQznBEXUP_8"
    key = os.environ.get("AG_UNDERSTANDING_API_KEY")
    if not key:
        sys.exit("Set AG_UNDERSTANDING_API_KEY in .env (see setup notes at the top).")
    return key


def _post(method: str, body: dict, timeout: int = 60) -> dict:
    url = f"{BASE_URL}:{method}?key={_api_key()}"
    req = urllib.request.Request(url, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="replace")[:800]
        hint = ""
        if e.code in (403, 429):
            hint = "\nHint: check the API is enabled, the key is allowed for it, and your project is allowlisted / has quota."
        raise RuntimeError(f"HTTP {e.code} from {method}: {detail}{hint}") from None


def _location(lat: float, lon: float) -> dict:
    return {"locationSpecifier": {"coordinates": {"latitude": lat, "longitude": lon}}}


def _features(resp: dict, container_key: str) -> list[dict]:
    """The API returns the FeatureCollection as a JSON *string* inside <container>.geojson."""
    raw = (resp.get(container_key) or {}).get("geojson")
    if not raw:
        return []
    fc = json.loads(raw) if isinstance(raw, str) else raw
    return fc.get("features", [])


def monitor_landscape(lat: float, lon: float) -> list[dict]:
    """Field boundaries + in-season crop predictions for the ~1 km S2 cell around the point."""
    return _features(_post("monitorLandscape", _location(lat, lon)), "monitoredLandscape")


def lookup_landscape(lat: float, lon: float, include_non_agri: bool = False) -> list[dict]:
    """Boundaries only (fields, trees, ponds...). Used as a fallback."""
    body = _location(lat, lon)
    if include_non_agri:
        body["includeNonAgriculturalAreas"] = True
    return _features(_post("lookupLandscape", body), "landscape")


# --------------------------------------------------------------------------
# Geometry (pure Python)
# --------------------------------------------------------------------------
def _rings(geom: dict) -> list[list[list[float]]]:
    """Outer rings of a Polygon or MultiPolygon."""
    if geom["type"] == "Polygon":
        return [geom["coordinates"][0]]
    if geom["type"] == "MultiPolygon":
        return [poly[0] for poly in geom["coordinates"]]
    return []


def _point_in_ring(lon: float, lat: float, ring: list[list[float]]) -> bool:
    inside = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / (yj - yi + 1e-15) + xi:
            inside = not inside
        j = i
    return inside


def point_in_feature(lon: float, lat: float, feature: dict) -> bool:
    return any(_point_in_ring(lon, lat, r) for r in _rings(feature.get("geometry") or {"type": ""}))


def distance_to_feature_m(lon: float, lat: float, feature: dict) -> float:
    """Approximate distance from the point to the nearest polygon vertex/edge, in metres."""
    kx, ky = 111_320 * math.cos(math.radians(lat)), 110_540
    px, py = lon * kx, lat * ky
    best = float("inf")
    for ring in _rings(feature.get("geometry") or {"type": ""}):
        pts = [(x * kx, y * ky) for x, y, *_ in ring]
        for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
            dx, dy = x2 - x1, y2 - y1
            t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / (dx * dx + dy * dy + 1e-12)))
            best = min(best, math.hypot(px - (x1 + t * dx), py - (y1 + t * dy)))
    return best


def find_farm_field(lat: float, lon: float, features: list[dict]) -> tuple[dict | None, str, float]:
    """Return (field feature, match type, distance_m). Prefers the field that contains the pin."""
    fields = [f for f in features if (f.get("properties") or {}).get("alu_type") == "field"]
    for f in fields:
        if point_in_feature(lon, lat, f):
            return f, "pin_inside_field", 0.0
    if not fields:
        return None, "no_fields_found", float("inf")
    nearest = min(fields, key=lambda f: distance_to_feature_m(lon, lat, f))
    d = distance_to_feature_m(lon, lat, nearest)
    if d <= NEAREST_FIELD_MAX_M:
        return nearest, "nearest_field", d
    return None, "no_field_near_pin", d


# --------------------------------------------------------------------------
# Interpretation
# --------------------------------------------------------------------------
def _ts(sec) -> str | None:
    try:
        return datetime.fromtimestamp(int(sec), tz=timezone.utc).date().isoformat()
    except (TypeError, ValueError, OSError):
        return None


def parse_predictions(props: dict) -> list[dict]:
    """Normalise monitoring_prediction entries into [{season_start, season_end, crops:[{crop, confidence}]}]."""
    preds = props.get("monitoring_prediction") or []
    if isinstance(preds, str):
        try:
            preds = json.loads(preds)
        except json.JSONDecodeError:
            preds = []
    if isinstance(preds, dict):
        preds = [preds]
    out = []
    for p in preds:
        crops = []
        for i in (1, 2, 3):
            name, conf = p.get(f"crop_{i}"), p.get(f"conf_{i}")
            if name and name not in ("NO_PREDICTION", "UNKNOWN_CROP"):
                crops.append({"crop": str(name).lower(), "confidence": conf})
        out.append({"season_start": _ts(p.get("start_timestamp_sec")),
                    "season_end": _ts(p.get("end_timestamp_sec")),
                    "crops": crops})
    out.sort(key=lambda s: s["season_start"] or "")
    return out


def _norm_crop(name: str | None) -> str | None:
    if not name:
        return None
    n = name.strip().lower()
    return CROP_SYNONYMS.get(n, n)


def compare_claims(field_ha: float | None, seasons: list[dict], crop: str | None,
                   claimed_ha: float | None, volume_kg: float | None) -> dict:
    out: dict = {}

    # Area
    if field_ha and claimed_ha:
        ratio = claimed_ha / field_ha
        out["area"] = {"field_ha": round(field_ha, 2), "claimed_ha": claimed_ha, "ratio": round(ratio, 2),
                       "status": "consistent" if 0.67 <= ratio <= 1.5 else "mismatch"}
    elif field_ha:
        out["area"] = {"field_ha": round(field_ha, 2), "status": "measured"}
    else:
        out["area"] = {"status": "not_checked"}

    # Crop
    claimed = _norm_crop(crop)
    latest = seasons[-1] if seasons else None
    if claimed and latest and latest["crops"]:
        predicted = [_norm_crop(c["crop"]) for c in latest["crops"]]
        out["crop"] = {"claimed": claimed, "predicted_top3": latest["crops"],
                       "status": "matches_top_prediction" if predicted[0] == claimed
                       else ("in_top3" if claimed in predicted else "not_in_predictions")}
    elif claimed:
        out["crop"] = {"claimed": claimed, "status": "no_prediction_available"}
    else:
        out["crop"] = {"status": "not_checked"}

    # Volume plausibility (uses the measured field area)
    rng = YIELD_T_PER_HA.get(claimed or "")
    if volume_kg and field_ha and rng:
        implied = (volume_kg / 1000) / field_ha
        out["volume"] = {"implied_t_per_ha": round(implied, 1), "typical_range_t_per_ha": list(rng),
                         "status": "plausible" if implied <= rng[1] * 1.2 else "too_high_for_area"}
    else:
        out["volume"] = {"status": "not_checked"}
    return out


# --------------------------------------------------------------------------
# Main entry point
# --------------------------------------------------------------------------
def farm_check(lat: float, lon: float, crop: str | None = None, claimed_ha: float | None = None,
               volume_kg: float | None = None) -> dict:
    source = "monitorLandscape"
    try:
        features = monitor_landscape(lat, lon)
    except RuntimeError as e:
        print(f"monitorLandscape failed, falling back to lookupLandscape: {e}", file=sys.stderr)
        features, source = lookup_landscape(lat, lon), "lookupLandscape"

    field, match, dist = find_farm_field(lat, lon, features)
    result: dict = {
        "location": {"lat": lat, "lon": lon},
        "source": f"Google Agricultural Understanding API ({source})",
        "features_in_cell": len(features),
        "field_match": {"type": match, "distance_m": None if dist == float("inf") else round(dist, 1)},
        "cannot_confirm": ["land ownership", "yield", "crop quality"],
    }
    if not field:
        result["field"] = None
        result["claims"] = compare_claims(None, [], crop, claimed_ha, volume_kg)
        return result

    props = field.get("properties") or {}
    area_ha = (props.get("area_sq_m") or 0) / 10_000 or None
    seasons = parse_predictions(props)
    confidence = props.get("class_confidence")
    result["field"] = {
        "id_plus_code": field.get("id"),
        "area_ha": round(area_ha, 2) if area_ha else None,
        "class_confidence": confidence,
        "low_confidence": isinstance(confidence, (int, float)) and confidence < MIN_FIELD_CONFIDENCE,
        "imagery_date": _ts(props.get("capture_timestamp_sec")),
        "seasons": seasons,
        "geometry": field.get("geometry"),
    }
    result["claims"] = compare_claims(area_ha, seasons, crop, claimed_ha, volume_kg)
    return result


def report_lines(r: dict) -> str:
    lines = ["🛰 *Farm check (Google Agricultural Understanding)*"]
    f = r.get("field")
    m = r["field_match"]
    if not f:
        lines.append("⚠ No mapped field found at this location. Ask the farmer to share their location while standing in the field.")
        return "\n".join(lines)

    where = "Pin is inside a mapped field" if m["type"] == "pin_inside_field" else f"Nearest mapped field is {m['distance_m']} m from the pin"
    conf = f" (confidence {f['class_confidence']})" if f.get("class_confidence") is not None else ""
    lines.append(f"{'✓' if m['type'] == 'pin_inside_field' else '⚠'} {where}{conf}")

    c = r["claims"]
    area = c["area"]
    if area.get("field_ha"):
        extra = f" (farmer stated {area['claimed_ha']} ha)" if area.get("claimed_ha") else ""
        lines.append(f"{'⚠' if area.get('status') == 'mismatch' else '✓'} Field area ~{area['field_ha']} ha{extra}")

    seasons = f.get("seasons") or []
    if seasons and seasons[-1]["crops"]:
        s = seasons[-1]
        top = ", ".join(f"{x['crop']} ({x['confidence']})" for x in s["crops"])
        lines.append(f"🌱 Likely crops this season: {top}")
        if s["season_start"] or s["season_end"]:
            lines.append(f"   Season: {s['season_start'] or '?'} → {s['season_end'] or '?'}")
    crop = c["crop"]
    if crop.get("status") == "matches_top_prediction":
        lines.append(f"✓ Stated crop ({crop['claimed']}) matches the top prediction")
    elif crop.get("status") == "in_top3":
        lines.append(f"⚠ Stated crop ({crop['claimed']}) is among the predictions, but not the top one")
    elif crop.get("status") == "not_in_predictions":
        lines.append(f"⚠ Stated crop ({crop['claimed']}) is not among the predicted crops")

    if c["volume"].get("status") == "too_high_for_area":
        lines.append(f"⚠ Offered volume implies {c['volume']['implied_t_per_ha']} t/ha, above the typical range")
    if f.get("low_confidence"):
        lines.append("⚠ Field boundary has low model confidence")
    lines.append("⚠ Land ownership not verified · predictions are estimates")
    if f.get("imagery_date"):
        lines.append(f"Imagery: {f['imagery_date']}")
    return "\n".join(lines)


def main() -> None:
    p = argparse.ArgumentParser(description="Farm check with Google's Agricultural Understanding API")
    p.add_argument("--lat", type=float, required=True)
    p.add_argument("--lon", type=float, required=True)
    p.add_argument("--crop", help="crop the farmer says they grow, e.g. maize")
    p.add_argument("--claimed-ha", type=float, help="field size the farmer states")
    p.add_argument("--volume-kg", type=float, help="volume the farmer is offering")
    p.add_argument("--save-geojson", help="save the matched field boundary to this file")
    a = p.parse_args()

    r = farm_check(a.lat, a.lon, a.crop, a.claimed_ha, a.volume_kg)
    printable = json.loads(json.dumps(r))
    if printable.get("field"):
        printable["field"].pop("geometry", None)  # keep console output readable
    print(json.dumps(printable, indent=2, ensure_ascii=False))
    print("\n" + report_lines(r))

    if a.save_geojson and r.get("field"):
        with open(a.save_geojson, "w", encoding="utf-8") as fh:
            json.dump({"type": "Feature", "geometry": r["field"]["geometry"],
                       "properties": {k: v for k, v in r["field"].items() if k != "geometry"}}, fh, indent=2)
        print(f"\nSaved field boundary to {a.save_geojson} (you can pass it to land_check_cdse.py --polygon)")


if __name__ == "__main__":
    main()
