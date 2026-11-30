"""
Ezina crop photo check using Claude Sonnet 5.5 via the Claude API (Anthropic).

Handles three kinds of photos:
  - harvested produce (tomatoes, maize grain/cobs, onions, ...)  -> visual quality grade
  - crop/plant/leaves in the field                                -> plant & leaf health
  - a mix of both                                                 -> both assessments

The result is always a VISUAL ESTIMATE. Moisture, aflatoxin, internal defects,
weight and residues cannot be judged from photos and are never "confirmed" here.

Setup:
    pip install anthropic pillow python-dotenv fastapi uvicorn python-multipart

    Create a .env file next to this script:
        ANTHROPIC_API_KEY=sk-ant-...
        CLAUDE_MODEL=claude-sonnet-5-5      # optional, this is the default

CLI (Windows PowerShell example):
    python crop_check.py "C:\\Users\\you\\Downloads\\tomato.jpg" "C:\\Users\\you\\Downloads\\leaves.jpg" --crop tomato --location "Kweneng, Botswana"

API:
    uvicorn crop_check:app --port 8001
    curl -F "photos=@tomato.jpg" -F "crop=tomato" http://127.0.0.1:8001/crop-check
"""

from __future__ import annotations

import argparse
import base64
import io
import json
import os
import sys
from pathlib import Path

import anthropic
from dotenv import load_dotenv
from PIL import Image, ImageOps

# Load ANTHROPIC_API_KEY (and optional CLAUDE_MODEL) from .env next to this script.
load_dotenv(Path(__file__).with_name(".env"))

MODEL_ID = os.environ.get("CLAUDE_MODEL", "claude-sonnet-5-5")

MAX_IMAGES = 5            # a few photos per check is plenty
MAX_EDGE_PX = 1568        # larger images just cost more tokens
JPEG_QUALITY = 85
MAX_TOKENS = 1500

if not os.environ.get("ANTHROPIC_API_KEY"):
    sys.exit("ANTHROPIC_API_KEY is not set. Add it to the .env file next to this script.")

client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY from the environment

# --------------------------------------------------------------------------
# Grading rubric: edit this to match the standard you follow per crop/country.
# --------------------------------------------------------------------------
SYSTEM_PROMPT = """You are Ezina's crop photo assessor for agricultural trade in Africa and India.
You look at photos sent by farmers on WhatsApp and give an honest VISUAL ESTIMATE.

First decide what each photo shows:
- "produce": harvested crop (fruit, vegetables, grain, cobs, bags, crates)
- "plant": growing crop, plants or leaves in the field
- "mixed": both
- "unclear" / "not_crop": cannot tell, or not a crop

For PRODUCE, judge only what is visible:
- colour and ripeness uniformity, size uniformity, surface defects (cracks, bruises,
  blemishes, rot, mould), insect damage, broken/discoloured grain, foreign matter.
- Give a grade using this rubric unless the crop needs different rules:
  A = uniform, clean, defects about 5% or less
  B = minor defects about 5-15%, still sellable
  C = defects about 15-30%, or noticeably mixed quality
  Reject = widespread rot, mould, heavy pest damage, or more than about 30% defects
- Estimate the defect percentage by roughly counting visible units where possible.

For PLANTS / LEAVES, judge only what is visible:
- overall vigour and colour, leaf spots, blight, mildew, rust, curling, wilting,
  yellowing patterns (possible nutrient deficiency), pest presence or damage, weeds.
- Name likely issues as "possible", never as a diagnosis, and suggest a practical next step
  (e.g. ask a local extension officer, inspect undersides of leaves, isolate affected plants).

Always:
- Say what you CANNOT assess from photos (moisture, aflatoxin, internal quality, weight,
  pesticide residue, taste, exact variety).
- If photos are blurry, dark, too far, or too few, set needs_better_photo=true and say
  exactly what photo to take.
- Use confidence "low" when unsure. Never invent details that are not visible.
- Write farmer_message in simple, friendly language (max ~3 short lines) suitable for WhatsApp.

You MUST respond by calling the record_crop_assessment tool exactly once.
Do not reply with plain text."""

ASSESSMENT_SCHEMA = {
    "type": "object",
    "properties": {
        "subject_type": {"type": "string", "enum": ["produce", "plant", "mixed", "unclear", "not_crop"]},
        "crop_identified": {"type": "string", "description": "e.g. 'tomato', 'maize', or 'unknown'"},
        "photo_quality": {"type": "string", "enum": ["good", "fair", "poor"]},
        "needs_better_photo": {"type": "boolean"},
        "photo_request": {"type": "string", "description": "What photo to send next, or empty"},
        "produce_assessment": {
            "type": ["object", "null"],
            "description": "Fill for produce or mixed photos, otherwise null",
            "properties": {
                "visual_grade_estimate": {"type": "string", "enum": ["A", "B", "C", "Reject", "Cannot grade"]},
                "estimated_defect_pct": {"type": ["number", "null"]},
                "observations": {"type": "array", "items": {"type": "string"}},
                "defects": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["visual_grade_estimate", "observations", "defects"],
        },
        "plant_assessment": {
            "type": ["object", "null"],
            "description": "Fill for plant or mixed photos, otherwise null",
            "properties": {
                "overall_health": {
                    "type": "string",
                    "enum": ["healthy", "minor_issues", "moderate_issues", "severe_issues", "cannot_assess"],
                },
                "possible_issues": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "issue": {"type": "string"},
                            "evidence": {"type": "string"},
                            "likelihood": {"type": "string", "enum": ["low", "medium", "high"]},
                        },
                        "required": ["issue", "evidence", "likelihood"],
                    },
                },
                "suggested_next_steps": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["overall_health", "possible_issues", "suggested_next_steps"],
        },
        "cannot_assess": {"type": "array", "items": {"type": "string"}},
        "confidence": {"type": "string", "enum": ["low", "medium", "high"]},
        "farmer_message": {"type": "string"},
    },
    "required": [
        "subject_type", "crop_identified", "photo_quality", "needs_better_photo",
        "cannot_assess", "confidence", "farmer_message",
    ],
}

TOOLS = [{
    "name": "record_crop_assessment",
    "description": "Record the visual assessment of the crop photos. Always call this exactly once.",
    "input_schema": ASSESSMENT_SCHEMA,
}]
# Sonnet 5.5 doesn't support forcing a specific tool, so we use "auto";
# the system prompt instructs the model to always call the tool.
TOOL_CHOICE = {"type": "auto"}


def prepare_image(raw: bytes) -> bytes:
    """Fix phone rotation, convert to RGB JPEG, and shrink to MAX_EDGE_PX."""
    img = Image.open(io.BytesIO(raw))
    img = ImageOps.exif_transpose(img).convert("RGB")
    img.thumbnail((MAX_EDGE_PX, MAX_EDGE_PX))
    out = io.BytesIO()
    img.save(out, format="JPEG", quality=JPEG_QUALITY)
    return out.getvalue()


def _extract_json(text: str) -> dict | None:
    """Fallback: pull the first JSON object out of a plain-text reply."""
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        return json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        return None


def assess_crop(images: list[bytes], crop_hint: str | None = None, location: str | None = None) -> dict:
    """Send 1-5 photos to Claude and return the structured assessment."""
    if not images:
        raise ValueError("At least one photo is required.")

    content: list[dict] = []
    for raw in images[:MAX_IMAGES]:
        content.append({
            "type": "image",
            "source": {
                "type": "base64",
                "media_type": "image/jpeg",
                "data": base64.standard_b64encode(prepare_image(raw)).decode("ascii"),
            },
        })

    context = [f"Number of photos: {len(content)}."]
    if crop_hint:
        context.append(f"Farmer says the crop is: {crop_hint}.")
    if location:
        context.append(f"Location: {location}.")
    context.append("Assess these photos and call the record_crop_assessment tool.")
    content.append({"type": "text", "text": " ".join(context)})

    response = client.messages.create(
        model=MODEL_ID,
        max_tokens=MAX_TOKENS,
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": content}],
        tools=TOOLS,
        tool_choice=TOOL_CHOICE,
    )

    usage = {"input_tokens": response.usage.input_tokens, "output_tokens": response.usage.output_tokens}

    # Normal case: the model called the tool.
    for block in response.content:
        if block.type == "tool_use" and block.name == "record_crop_assessment":
            result = dict(block.input)
            result["usage"] = usage
            return result

    # Fallback: the model answered in text. Try to pull out a JSON object.
    text = "".join(getattr(b, "text", "") for b in response.content if b.type == "text")
    result = _extract_json(text)
    if result is not None:
        result["usage"] = usage
        return result

    raise RuntimeError(f"Model did not return a structured assessment. Reply was: {text[:500]}")


def whatsapp_reply(result: dict) -> str:
    """Short WhatsApp-formatted reply built from the assessment."""
    if result.get("needs_better_photo"):
        return f"📸 {result.get('photo_request') or 'Please send a clearer photo in daylight.'}"

    lines = []
    produce = result.get("produce_assessment")
    plant = result.get("plant_assessment")

    if produce and produce.get("visual_grade_estimate") not in (None, "Cannot grade"):
        pct = produce.get("estimated_defect_pct")
        defect = f", ~{pct:.0f}% visible defects" if isinstance(pct, (int, float)) else ""
        lines.append(f"📸 *Visual estimate:* likely *Grade {produce['visual_grade_estimate']}*{defect}.")

    if plant and plant.get("overall_health") not in (None, "cannot_assess"):
        issues = [i["issue"] for i in plant.get("possible_issues", []) if i.get("likelihood") != "low"]
        health = plant["overall_health"].replace("_", " ")
        extra = f" (possible: {', '.join(issues[:2])})" if issues else ""
        lines.append(f"🌿 *Plant health:* {health}{extra}.")

    lines.append(result.get("farmer_message", "").strip())
    lines.append(f"Confidence: {result.get('confidence', 'low')}. Final grade is confirmed at inspection.")
    return "\n".join(line for line in lines if line)


# --------------------------------------------------------------------------
# Optional FastAPI endpoint (mount into your existing app or run separately)
# --------------------------------------------------------------------------
try:
    from fastapi import FastAPI, File, Form, HTTPException, UploadFile

    app = FastAPI(title="Ezina crop check")

    @app.post("/crop-check")
    async def crop_check(
        photos: list[UploadFile] = File(...),
        crop: str | None = Form(None),
        location: str | None = Form(None),
    ):
        if len(photos) > MAX_IMAGES:
            raise HTTPException(400, f"Send at most {MAX_IMAGES} photos.")
        images = [await p.read() for p in photos]
        try:
            result = assess_crop(images, crop_hint=crop, location=location)
        except ValueError as e:
            raise HTTPException(400, str(e))
        except anthropic.APIError as e:
            raise HTTPException(502, f"Claude API error: {e}")
        return {"assessment": result, "whatsapp_reply": whatsapp_reply(result)}
except ImportError:  # FastAPI not installed: CLI still works
    app = None


def main() -> None:
    parser = argparse.ArgumentParser(description="Visual crop check with Claude (Claude API)")
    parser.add_argument("photos", nargs="+", help="1-5 photo files (produce and/or plants/leaves)")
    parser.add_argument("--crop", help="crop name from the farmer, e.g. tomato")
    parser.add_argument("--location", help="e.g. 'Kweneng, Botswana'")
    args = parser.parse_args()

    images = []
    for path in args.photos:
        p = Path(path)
        if not p.is_file():
            sys.exit(f"Photo not found: {p}\nTip: in File Explorer, Shift + right-click the photo -> 'Copy as path'.")
        images.append(p.read_bytes())

    result = assess_crop(images, crop_hint=args.crop, location=args.location)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    print("\n--- WhatsApp reply ---\n" + whatsapp_reply(result))


if __name__ == "__main__":
    main()