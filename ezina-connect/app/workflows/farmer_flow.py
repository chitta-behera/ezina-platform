"""Farmer registration: step order, answer checks, Back / Skip and edit groups. Pure, deterministic (no I/O).

The current step is derived from the answers: it is the first applicable step without an answer (or a Skip), and
REVIEW once everything is answered. Back clears the previous step's answer; editing clears a field group. So
corrections, resuming after a pause and needs_info updates need no special cases.
"""
from __future__ import annotations

from ezina_domain.review_fields import FARMER_FIELD_LABELS
from ezina_domain import countries
from app.enums import FarmerType, Step
from app.schemas.conversation import Draft
from app.workflows import identity_flow
from app.workflows import validators as v

ORG_STEPS = [Step.ORG_NAME, Step.LEGAL_STRUCTURE, Step.REG_NUMBER, Step.MEMBER_COUNT, Step.APPLICANT_ROLE,
             Step.ORG_CERTIFICATE]
OPTIONAL = {Step.REG_NUMBER, Step.ORG_CERTIFICATE, Step.COLLECT_ID_DOCUMENT, Step.COLLECT_SELFIE}
TEXT_STEPS = {Step.NAME, Step.FARMER_TYPE_OTHER, Step.ADDRESS, Step.ORG_NAME, Step.REG_NUMBER, Step.MEMBER_COUNT,
              Step.APPLICANT_ROLE}
CHOICE_STEPS = {Step.FARMER_TYPE, Step.LEGAL_STRUCTURE}
MEDIA_STEPS = {Step.ORG_CERTIFICATE, Step.COLLECT_ID_DOCUMENT, Step.COLLECT_SELFIE}

# (code, list title <= 24 chars, description)
FARMER_TYPES: list[tuple[str, str, str | None]] = [
    (FarmerType.INDIVIDUAL, "Individual farmer", None),
    (FarmerType.GROUP, "Farmer group", None),
    (FarmerType.COOPERATIVE, "Cooperative / FPO", "Agricultural cooperative / FPO"),
    (FarmerType.COMMERCIAL, "Commercial farm", "Commercial farm / agribusiness"),
    (FarmerType.OTHER, "Other", None),
]
LEGAL_STRUCTURES: dict[str, list[tuple[str, str, str | None]]] = {
    FarmerType.GROUP: [
        ("unregistered", "Unregistered", None),
        ("shg", "Self-help group (SHG)", None),
        ("jlg", "Joint liability group", "JLG"),
        ("society", "Society", None),
    ],
    FarmerType.COOPERATIVE: [
        ("producer_company", "Producer company", None),
        ("cooperative_society", "Cooperative society", None),
        ("society", "Society", None),
        ("trust", "Trust", None),
        ("section_8", "Section 8 company", None),
    ],
    FarmerType.COMMERCIAL: [
        ("proprietorship", "Proprietorship", None),
        ("partnership", "Partnership", None),
        ("llp", "LLP", "Limited liability partnership"),
        ("pvt_ltd", "Private limited", "Pvt Ltd company"),
        ("public_ltd", "Public limited", "Public Ltd company"),
    ],
    FarmerType.OTHER: [
        ("unregistered", "Unregistered", None),
        ("society", "Society", None),
        ("trust", "Trust", None),
        ("company", "Company", None),
        ("other", "Other", None),
    ],
}

# Field groups: what "Edit" offers at the review, and what Ops can ask for in a needs_info request.
GROUPS: dict[str, list[Step]] = {
    "name": [Step.NAME],
    "farmer_type": [Step.FARMER_TYPE, Step.FARMER_TYPE_OTHER],
    "address": [Step.ADDRESS],
    "organization": list(ORG_STEPS),
    "id_document": [Step.COLLECT_ID_DOCUMENT],
    "selfie": [Step.COLLECT_SELFIE],
}
GROUP_LABELS = FARMER_FIELD_LABELS  # shared with ezina-core (ezina_domain.review_fields)


def is_org(d: Draft) -> bool:
    return bool(d.farmer_type) and d.farmer_type != FarmerType.INDIVIDUAL


def order(d: Draft) -> list[Step]:
    steps = [Step.NAME, Step.FARMER_TYPE]
    if d.farmer_type == FarmerType.OTHER:
        steps.append(Step.FARMER_TYPE_OTHER)
    steps.append(Step.ADDRESS)
    if is_org(d):
        steps += ORG_STEPS
    return steps + [Step.COLLECT_ID_DOCUMENT, Step.COLLECT_SELFIE]


def is_done(d: Draft, step: Step) -> bool:
    match step:
        case Step.NAME:
            return bool(d.full_name)
        case Step.FARMER_TYPE:
            return bool(d.farmer_type)
        case Step.FARMER_TYPE_OTHER:
            return bool(d.farmer_type_other)
        case Step.ADDRESS:
            return d.has_address
        case Step.ORG_NAME:
            return bool(d.org_name)
        case Step.LEGAL_STRUCTURE:
            return bool(d.legal_structure)
        case Step.REG_NUMBER:
            return bool(d.registration_number) or d.registration_number_skipped
        case Step.MEMBER_COUNT:
            return d.member_count is not None
        case Step.APPLICANT_ROLE:
            return bool(d.applicant_role)
        case Step.ORG_CERTIFICATE:
            return bool(d.org_certificate_media) or d.org_certificate_skipped
        case Step.COLLECT_ID_DOCUMENT:
            return identity_flow.id_resolved(d)
        case Step.COLLECT_SELFIE:
            return identity_flow.selfie_resolved(d)
    return True


def next_step(d: Draft) -> Step:
    return next((s for s in order(d) if not is_done(d, s)), Step.REVIEW)


def prev_step(d: Draft, step: Step) -> Step | None:
    """The step Back goes to, or None (first question, or the previous one may not be changed in this update)."""
    steps = order(d)
    if step == Step.REVIEW:
        candidates = steps
    elif step in steps:
        candidates = steps[: steps.index(step)]
    else:
        return None
    allowed = allowed_steps(d)
    for s in reversed(candidates):
        if allowed is None or s in allowed:
            return s
    return None


def allowed_steps(d: Draft) -> set[Step] | None:
    if d.allowed_groups is None:
        return None
    return {s for g in d.allowed_groups for s in GROUPS.get(g, [])}


def clear_step(d: Draft, step: Step) -> None:
    """Forget one step's answer (the draft only; stored files are dealt with on submit)."""
    match step:
        case Step.NAME:
            d.full_name = None
        case Step.FARMER_TYPE:
            d.farmer_type = None
        case Step.FARMER_TYPE_OTHER:
            d.farmer_type_other = None
        case Step.ADDRESS:
            d.address_text = d.address_lat = d.address_lng = None
        case Step.ORG_NAME:
            d.org_name = None
        case Step.LEGAL_STRUCTURE:
            d.legal_structure = None
        case Step.REG_NUMBER:
            d.registration_number, d.registration_number_skipped = None, False
        case Step.MEMBER_COUNT:
            d.member_count = None
        case Step.APPLICANT_ROLE:
            d.applicant_role = None
        case Step.ORG_CERTIFICATE:
            d.org_certificate_media, d.org_certificate_skipped = None, False
        case Step.COLLECT_ID_DOCUMENT:
            identity_flow.reset_id(d)
        case Step.COLLECT_SELFIE:
            d.selfie_doc, d.selfie_deferred, d.selfie_needs_help = None, False, False
            d.selfie_attempts, d.face_check_doc, d.face_choice_pending = 0, None, False


def clear_group(d: Draft, group: str) -> None:
    for s in GROUPS[group]:
        clear_step(d, s)


def edit_groups(d: Draft) -> list[str]:
    """Groups the farmer may pick from "Edit" (organization only for organisations; needs_info: only those asked)."""
    groups = [g for g in GROUPS if g != "organization" or is_org(d)]
    if d.allowed_groups is not None:
        groups = [g for g in groups if g in d.allowed_groups]
    return groups


def start_edit(d: Draft, group: str) -> None:
    d.edit_snapshot = d.model_dump(mode="json", exclude={"edit_snapshot", "editing", "pending"})
    d.editing = group
    clear_group(d, group)


def restore_edit(d: Draft) -> Draft:
    """Back while editing: the answers as they were before the edit."""
    snap = d.edit_snapshot or {}
    restored = Draft.model_validate({**snap, "allowed_groups": d.allowed_groups})
    return restored


def finish_edit(d: Draft) -> None:
    d.editing, d.edit_snapshot = None, None


def type_options(d: Draft | None = None) -> list[tuple[str, str, str | None]]:
    """The farmer types; the cooperative's label is the country's ("Cooperative" in Zambia)."""
    label = countries.farmer_profile(d.country if d else None).cooperative_label
    return [(c, label, None) if c == FarmerType.COOPERATIVE and label != t else (c, t, desc)
            for c, t, desc in FARMER_TYPES]


def legal_options(d: Draft) -> list[tuple[str, str, str | None]]:
    """The country's one list for every organisation type (Zambia), else the per-type lists above."""
    if d.farmer_type not in LEGAL_STRUCTURES:
        return []
    own = countries.farmer_profile(d.country).legal_structures
    if own:
        return [(code, label, None) for code, label in own]
    return LEGAL_STRUCTURES[d.farmer_type]


def option_label(options: list[tuple[str, str, str | None]], code: str | None) -> str:
    for c, title, desc in options:
        if c == code:
            return desc or title
    return code or ""


def match_option(options: list[tuple[str, str, str | None]], text: str) -> str | None:
    """A typed choice: its number in the list ("2"), its title or its description (case-insensitive)."""
    t = (text or "").strip().lower().rstrip(".")
    if t.isdigit() and 1 <= int(t) <= len(options):
        return options[int(t) - 1][0]
    for code, title, desc in options:
        if t in {title.lower(), (desc or "").lower(), code.lower()}:
            return code
    return None


def apply_choice(d: Draft, step: Step, code: str) -> bool:
    """A chosen option. False when the code is not an option of this step."""
    if step == Step.FARMER_TYPE and code in {c for c, _, _ in FARMER_TYPES}:
        d.farmer_type = code
        if code != FarmerType.OTHER:
            d.farmer_type_other = None
        if d.legal_structure and d.legal_structure not in {c for c, _, _ in legal_options(d)}:
            d.legal_structure = None  # not a legal structure of the new type: asked again
        return True
    if step == Step.LEGAL_STRUCTURE and code in {c for c, _, _ in legal_options(d)}:
        d.legal_structure = code
        return True
    return False


def apply_text(d: Draft, step: Step, text: str) -> None:
    """A typed answer. Raises ValidationFailure with the message for the farmer."""
    match step:
        case Step.NAME:
            d.full_name = v.validate_name(text)
        case Step.FARMER_TYPE_OTHER:
            d.farmer_type_other = v.validate_text(text, field="farmer_type_other", label="description")
        case Step.ADDRESS:
            d.address_text, d.address_lat, d.address_lng = v.validate_address(text, d.country), None, None
        case Step.ORG_NAME:
            d.org_name = v.validate_text(text, field="org_name", label="organization name")
        case Step.REG_NUMBER:
            d.registration_number, d.registration_number_skipped = v.validate_registration_number(text), False
        case Step.MEMBER_COUNT:
            d.member_count = v.validate_member_count(text)
        case Step.APPLICANT_ROLE:
            d.applicant_role = v.validate_text(text, field="applicant_role", label="role", max_len=100)
        case Step.FARMER_TYPE | Step.LEGAL_STRUCTURE:
            options = type_options(d) if step == Step.FARMER_TYPE else legal_options(d)
            code = match_option(options, text)
            if code is None or not apply_choice(d, step, code):
                raise v.ValidationFailure(step.value.lower(), "Please choose one of the options from the list.")
        case _:
            raise v.ValidationFailure(step.value.lower(), "")


def apply_address_pin(d: Draft, lat: float, lng: float, name: str | None, address: str | None) -> None:
    """A WhatsApp location pin at the address step: the coordinates, plus the place name/address when WhatsApp sends
    one (a pin of the current location usually has neither)."""
    parts = [p.strip() for p in (name, address) if p and p.strip()]
    text = ", ".join(dict.fromkeys(parts))[:300] or None
    d.address_text, d.address_lat, d.address_lng = text, lat, lng


def apply_skip(d: Draft, step: Step) -> bool:
    """Skip an optional step. False when the step can't be skipped."""
    match step:
        case Step.REG_NUMBER:
            d.registration_number, d.registration_number_skipped = None, True
        case Step.ORG_CERTIFICATE:
            d.org_certificate_media, d.org_certificate_skipped = None, True
        case Step.COLLECT_ID_DOCUMENT:
            d.id_deferred = True
        case Step.COLLECT_SELFIE:
            d.selfie_deferred = True
        case _:
            return False
    return True
