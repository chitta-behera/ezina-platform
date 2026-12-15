"""COLLECT_ID_DOCUMENT and COLLECT_SELFIE: pure, deterministic logic (no I/O).

Used by the farmer registration flow (and by a needs_info update of the ID or selfie). Claude never takes part in
these decisions; it never sees identity images or anything read from them.
"""
from __future__ import annotations

import re
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import logging

from ezina_domain import countries
from app.enums import IdentityStatus, Step
from app.schemas.conversation import Draft

log = logging.getLogger("ezina.identity")
IDENTITY_STAGES = (Step.COLLECT_ID_DOCUMENT, Step.COLLECT_SELFIE)
CHALLENGE_RANGE = (1, 5)


IdType = countries.IdDocument  # an ID a country accepts: code, name, short, verify_doc_type, back, mask, name_labels
_warned: set[str] = set()


def id_types(country: str | None) -> list[IdType]:
    """The farmer IDs of the farmer's country (countries.yaml `id_documents`, in the listed order). A country without
    them (an unknown calling code, or none set up yet): one generic choice, and a warning in the log (once)."""
    docs = countries.id_documents(country)
    if docs:
        return list(docs)
    key = (country or "").upper() or "unknown"
    if key not in _warned:
        _warned.add(key)
        log.warning("no ID documents configured for this country: the generic photo ID is asked for",
                    extra={"country": key})
    return [countries.generic_id_document()]


def find_type(country: str | None, code: str | None) -> IdType | None:
    return next((t for t in id_types(country) if t.code == code), None)


def extraction_for(country: str | None, code: str | None) -> IdType | None:
    """The ID type with its name-check settings, or None (an unknown code)."""
    return find_type(country, code)


def _squash(text: str) -> str:
    return re.sub(r"[^a-z0-9 ]", "", (text or "").lower()).strip()


def match_type_text(country: str | None, text: str) -> IdType | None:
    """Deterministic match of a typed ID type ("omang", "driving license") to the country's list."""
    low = _squash(text).replace("license", "licence")
    if not low:
        return None
    for t in id_types(country):
        names = {_squash(t.name), _squash(t.short), t.code.lower().replace("_", " ")}
        words = {n.split(" ")[0] for n in names if n} | {w.strip("()") for n in names for w in n.split() if len(w) >= 3}
        if low in names or low in words:
            return t
    return None


# ------------------------------------------------------------------ stage logic
def id_applicable(draft: Draft) -> bool:
    """Always True now: a country without its own ID list gets the generic photo ID (kept for the callers)."""
    return bool(id_types(draft.id_country))


def id_resolved(draft: Draft) -> bool:
    return (not id_applicable(draft)) or draft.id_received or draft.id_deferred or draft.id_needs_help


def selfie_resolved(draft: Draft) -> bool:
    return draft.selfie_received or draft.selfie_deferred or draft.selfie_needs_help


def next_identity_stage(draft: Draft) -> Step | None:
    if not id_resolved(draft):
        return Step.COLLECT_ID_DOCUMENT
    if not selfie_resolved(draft):
        return Step.COLLECT_SELFIE
    return None


def id_status(draft: Draft) -> IdentityStatus:
    if draft.id_received:
        return IdentityStatus.RECEIVED
    if draft.id_deferred:
        return IdentityStatus.DEFERRED
    if draft.id_needs_help or not id_applicable(draft):
        return IdentityStatus.NEEDS_HELP
    return IdentityStatus.NOT_PROVIDED


def selfie_status(draft: Draft) -> IdentityStatus:
    if draft.selfie_received:
        return IdentityStatus.RECEIVED
    if draft.selfie_deferred:
        return IdentityStatus.DEFERRED
    if draft.selfie_needs_help:
        return IdentityStatus.NEEDS_HELP
    return IdentityStatus.NOT_PROVIDED


def reset_id(draft: Draft) -> None:
    draft.id_type, draft.id_back_required = None, False
    draft.id_front_doc = draft.id_back_doc = None
    draft.id_attempts = 0
    draft.id_deferred = draft.id_needs_help = False
    draft.name_check_doc, draft.name_choice_pending, draft.name_awaiting = None, False, False  # attempts are kept


def select_type(draft: Draft, id_type: IdType) -> None:
    reset_id(draft)
    draft.id_type, draft.id_back_required = id_type.code, id_type.back


def ensure_single_type(draft: Draft) -> None:
    """A country with exactly one ID (Kenya; a country without a list: the generic photo ID): chosen without asking.
    Several IDs: the farmer chooses one first (the list), then is asked for that ID's photo."""
    types = id_types(draft.id_country)
    if not draft.id_type and len(types) == 1:
        draft.id_type, draft.id_back_required = types[0].code, types[0].back


# ------------------------------------------------------------------ liveness challenge
def challenge_text(n: int) -> str:
    return f"hold up *{n} finger{'s' if n != 1 else ''}* next to your face"


def issue_challenge(draft: Draft, now: datetime) -> int:
    """New random challenge (1-5), different from the previous one."""
    options = [n for n in range(CHALLENGE_RANGE[0], CHALLENGE_RANGE[1] + 1) if n != draft.selfie_challenge]
    draft.selfie_challenge = secrets.choice(options)
    draft.selfie_challenge_at = now
    return draft.selfie_challenge


def challenge_expired(draft: Draft, at: datetime, ttl_minutes: int) -> bool:
    """True when there is no challenge, or `at` (the selfie's arrival time) is past the challenge's lifetime."""
    if draft.selfie_challenge is None or draft.selfie_challenge_at is None:
        return True
    issued = draft.selfie_challenge_at
    issued = issued if issued.tzinfo else issued.replace(tzinfo=UTC)
    return at - issued > timedelta(minutes=ttl_minutes)
