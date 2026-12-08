"""Crop registration and crop edit: step order, answer checks, Back / Skip and edit groups. Pure (no I/O).

Same pattern as farmer_flow: the current step is the first applicable step without an answer, CROP_REVIEW when all
are answered. Quantities and areas keep the raw value and unit; the normalised hectares / kg are computed here.
"""
from __future__ import annotations

from datetime import date

from app.enums import Step
from app.schemas.conversation import CropDraft
from app.workflows import crop_catalog, units
from app.workflows import validators as v

PHOTOS_REQUIRED = 2
OPTIONAL = {Step.FARM_LOCATION, Step.VARIETY}
MAX_QTY_KG = 100_000_000
MAX_KG_PER_BAG = 500

GROUPS: dict[str, list[Step]] = {
    "crop": [Step.CROP_NAME],
    "location": [Step.FARM_LOCATION],
    "area": [Step.AREA_VALUE, Step.AREA_UNIT],
    "variety": [Step.VARIETY],
    "planting": [Step.PLANTING_MONTH],
    "harvest": [Step.HARVEST_MONTH],
    "quantity": [Step.QTY_VALUE, Step.QTY_UNIT, Step.KG_PER_BAG, Step.SALE_QTY],
    "sale": [Step.SALE_QTY],
    "photos": [Step.CROP_PHOTOS],
}
GROUP_LABELS = {
    "crop": "Crop",
    "location": "Farm location",
    "area": "Area planted",
    "variety": "Variety",
    "planting": "Planting month",
    "harvest": "Harvest month",
    "quantity": "Expected quantity",
    "sale": "Quantity for sale",
    "photos": "Photos",
}

AREA_OPTIONS = [("acre", "Acres", None), ("hectare", "Hectares", None)]
QTY_OPTIONS = [("kg", "kg", None), ("bag", "Bags", None), ("tonne", "Tonnes", None)]


def order(c: CropDraft) -> list[Step]:
    steps = [Step.CROP_NAME, Step.FARM_LOCATION, Step.AREA_VALUE, Step.AREA_UNIT, Step.VARIETY,
             Step.PLANTING_MONTH, Step.HARVEST_MONTH, Step.QTY_VALUE, Step.QTY_UNIT]
    if c.qty_unit == "bag":
        steps.append(Step.KG_PER_BAG)
    return steps + [Step.SALE_QTY, Step.CROP_PHOTOS]


def is_done(c: CropDraft, step: Step) -> bool:
    match step:
        case Step.CROP_NAME | Step.CROP_PICK:
            return bool(c.crop_id)
        case Step.FARM_LOCATION:
            return c.has_location or c.location_skipped
        case Step.AREA_VALUE:
            return c.area_value is not None
        case Step.AREA_UNIT:
            return c.area_unit is not None
        case Step.VARIETY:
            return bool(c.variety_text) or c.variety_unknown or c.variety_skipped
        case Step.PLANTING_MONTH:
            return c.planting_month is not None
        case Step.HARVEST_MONTH:
            return c.harvest_month is not None
        case Step.QTY_VALUE:
            return c.qty_value is not None
        case Step.QTY_UNIT:
            return c.qty_unit is not None
        case Step.KG_PER_BAG:
            return c.kg_per_bag is not None
        case Step.SALE_QTY:
            return c.sale_value is not None
        case Step.CROP_PHOTOS:
            return len(c.photo_ids) >= PHOTOS_REQUIRED
    return True


def next_step(c: CropDraft) -> Step:
    for s in order(c):
        if not is_done(c, s):
            if s == Step.CROP_NAME and c.crop_candidates:
                return Step.CROP_PICK
            return s
    return Step.CROP_REVIEW


def prev_step(c: CropDraft, step: Step) -> Step | None:
    if step == Step.CROP_PICK:
        return Step.CROP_NAME
    steps = order(c)
    if step == Step.CROP_REVIEW:
        return steps[-1]
    if step not in steps or steps.index(step) == 0:
        return None
    return steps[steps.index(step) - 1]


def clear_step(c: CropDraft, step: Step) -> None:
    match step:
        case Step.CROP_NAME | Step.CROP_PICK:
            c.crop_id, c.crop_candidates = None, []
            c.variety_id = c.variety_type = None  # a variety belongs to its crop
        case Step.FARM_LOCATION:
            c.latitude = c.longitude = c.location_accuracy = None
            c.location_skipped = False
        case Step.AREA_VALUE:
            c.area_value = None
        case Step.AREA_UNIT:
            c.area_unit = None
        case Step.VARIETY:
            c.variety_text = c.variety_id = c.variety_type = None
            c.variety_unknown = c.variety_skipped = False
        case Step.PLANTING_MONTH:
            c.planting_month = None
        case Step.HARVEST_MONTH:
            c.harvest_month = None
        case Step.QTY_VALUE:
            c.qty_value = None
        case Step.QTY_UNIT:
            c.qty_unit = None
            c.kg_per_bag = None
        case Step.KG_PER_BAG:
            c.kg_per_bag = None
        case Step.SALE_QTY:
            c.sale_value = None
        case Step.CROP_PHOTOS:
            c.replaced_photo_ids = list(dict.fromkeys(c.replaced_photo_ids + c.photo_ids))
            c.photo_ids = []


def clear_group(c: CropDraft, group: str) -> None:
    for s in GROUPS[group]:
        clear_step(c, s)


def edit_groups(c: CropDraft) -> list[str]:
    groups = list(GROUPS)
    if c.allowed_groups is not None:
        groups = [g for g in groups if g in c.allowed_groups]
    return groups


def start_edit(c: CropDraft, group: str) -> None:
    c.edit_snapshot = c.model_dump(mode="json", exclude={"edit_snapshot", "editing", "pending"})
    c.editing = group
    clear_group(c, group)


def restore_edit(c: CropDraft) -> CropDraft:
    return CropDraft.model_validate({**(c.edit_snapshot or {}), "allowed_groups": c.allowed_groups})


def finish_edit(c: CropDraft) -> None:
    c.editing, c.edit_snapshot = None, None


# ------------------------------------------------------------------ answers
def set_crop(c: CropDraft, crop_id: str) -> bool:
    if crop_catalog.get(crop_id) is None:
        return False
    if c.crop_id != crop_id:
        c.variety_id = c.variety_type = None
        if c.variety_text:  # re-read the typed variety against the new crop's list
            vv = crop_catalog.match_variety(crop_id, c.variety_text)
            if vv:
                c.variety_id, c.variety_type = vv.id, vv.type
    c.crop_id, c.crop_candidates = crop_id, []
    return True


def apply_crop_text(c: CropDraft, text: str) -> list[str]:
    """Match a typed crop name. Returns the candidates (also kept on the draft); empty when nothing matched."""
    found = crop_catalog.match(text)
    c.crop_id, c.crop_candidates = None, found
    return found


def apply_area_text(c: CropDraft, text: str) -> None:
    num, word = v.parse_amount(text)
    unit = units.area_unit_from_text(word) if word else None
    msg = "Please type the area planted as a number greater than 0, for example *2.5*."
    num = v.validate_positive(num, field="area_value", message=msg)
    if unit:
        v.validate_area(num, unit)
        c.area_unit = unit
    elif c.area_unit:
        v.validate_area(num, c.area_unit)
    c.area_value = num


def apply_area_unit(c: CropDraft, unit: str) -> None:
    unit = units.area_unit_from_text(unit) or unit
    if unit not in units.AREA_UNITS:
        raise v.ValidationFailure("area_unit", "Please choose Acres or Hectares.")
    if c.area_value is not None:
        v.validate_area(c.area_value, unit)
    c.area_unit = unit


def apply_variety_text(c: CropDraft, text: str) -> None:
    t = v.validate_text(text, field="variety", label="variety name", min_len=1)
    c.variety_unknown = c.variety_skipped = False
    found = crop_catalog.match_variety(c.crop_id, t)
    c.variety_text = found.name if found else t
    c.variety_id, c.variety_type = (found.id, found.type) if found else (None, None)


def set_variety_unknown(c: CropDraft) -> None:
    c.variety_text = c.variety_id = c.variety_type = None
    c.variety_unknown, c.variety_skipped = True, False


def apply_planting(c: CropDraft, month: date, today: date) -> bool:
    """Set the planting month. True when it needs the "more than 2 years ago" confirmation first (not set yet)."""
    if v.validate_planting_month(month, today):
        return True
    set_planting(c, month)
    return False


def set_planting(c: CropDraft, month: date) -> None:
    c.planting_month = month
    if c.harvest_month and c.harvest_month < month:
        c.harvest_month = None  # no longer valid: asked again


def apply_harvest(c: CropDraft, month: date) -> None:
    if c.planting_month is None:
        raise v.ValidationFailure("harvest_month", "Please give the planting month first.")
    c.harvest_month = v.validate_harvest_month(month, c.planting_month)


def apply_qty_text(c: CropDraft, text: str) -> None:
    num, word = v.parse_amount(text)
    unit = units.qty_unit_from_text(word) if word else None
    num = v.validate_positive(num, field="qty_value",
                              message="Please type the expected quantity as a number greater than 0, for example *500*.")
    c.qty_value = num
    if unit:
        apply_qty_unit(c, unit)
    _check_qty(c)


def apply_qty_unit(c: CropDraft, unit: str) -> None:
    unit = units.qty_unit_from_text(unit) or unit
    if unit not in units.QTY_UNITS:
        raise v.ValidationFailure("qty_unit", "Please choose kg, Bags or Tonnes.")
    c.qty_unit = unit
    if unit != "bag":
        c.kg_per_bag = None
    _check_qty(c)


def apply_kg_per_bag(c: CropDraft, text: str) -> None:
    c.kg_per_bag = v.validate_positive(
        v.parse_number(text), field="kg_per_bag", maximum=MAX_KG_PER_BAG,
        message="Please type how many kg one bag holds, for example *90*.",
    )
    _check_qty(c)


def _check_qty(c: CropDraft) -> None:
    kg = expected_kg(c)
    if kg is not None and kg > MAX_QTY_KG:
        c.qty_value = None
        raise v.ValidationFailure("qty_value", "That quantity looks too large. Please check the number and type it again.")


def apply_sale_text(c: CropDraft, text: str) -> None:
    t = (text or "").strip().lower()
    if t in {"all", "all of it", "everything"} and c.qty_value is not None:
        c.sale_value = c.qty_value
        return
    num = v.parse_number(text)
    if num is None or num < 0:
        raise v.ValidationFailure("sale_value", "Please type the quantity available for sale as a number, for example *300*.")
    if c.qty_value is not None and num > c.qty_value:
        raise v.ValidationFailure(
            "sale_value",
            f"The quantity for sale can't be more than the expected harvest "
            f"({units.fmt_number(c.qty_value)} {units.QTY_LABEL.get(c.qty_unit or '', '')}). Please type it again.",
        )
    c.sale_value = num


def expected_kg(c: CropDraft) -> float | None:
    if c.qty_value is None or c.qty_unit is None:
        return None
    if c.qty_unit == "bag" and not c.kg_per_bag:
        return None
    return units.to_kg(c.qty_value, c.qty_unit, c.kg_per_bag)


def sale_kg(c: CropDraft) -> float | None:
    if c.sale_value is None or c.qty_unit is None:
        return None
    if c.qty_unit == "bag" and not c.kg_per_bag:
        return None
    return units.to_kg(c.sale_value, c.qty_unit, c.kg_per_bag)


def area_hectares(c: CropDraft) -> float | None:
    if c.area_value is None or c.area_unit is None:
        return None
    return units.to_hectares(c.area_value, c.area_unit)


def apply_skip(c: CropDraft, step: Step) -> bool:
    if step == Step.FARM_LOCATION:
        c.latitude = c.longitude = c.location_accuracy = None
        c.location_skipped = True
        return True
    if step == Step.VARIETY:
        c.variety_text = c.variety_id = c.variety_type = None
        c.variety_unknown, c.variety_skipped = False, True
        return True
    return False


def complete(c: CropDraft) -> bool:
    return next_step(c) == Step.CROP_REVIEW
