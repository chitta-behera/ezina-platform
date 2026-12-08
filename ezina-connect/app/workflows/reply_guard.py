"""Checks Claude's drafted reply before it is sent. Failing replies are replaced by templates."""
from __future__ import annotations

import re


MAX_REPLY_CHARS = 700

_VERIFICATION_CLAIM = re.compile(
    r"\b(you (are|have been|'re) (now )?(verified|approved|accepted)|(is|are|been) (now )?verified|"
    r"verification (is )?(complete|successful|approved)|account (is )?(now )?(verified|approved))\b",
    re.I,
)
_PROMISES = re.compile(
    r"\b(guarantee[sd]?|you will (definitely )?(earn|get paid|sell)|buyers will (buy|contact|pay)|"
    r"assured (sales|income|price)|we promise|promise (you )?(buyers|sales|income|a price)|"
    r"you will make money|guaranteed (income|sale|price))\b",
    re.I,
)
_SENSITIVE_ASK = re.compile(
    r"\b(national id|id number|passport number|bank (account|details)|account number|"
    r"password|\botp\b|one[- ]time (pin|password)|\bpin\b|credit card|card number)\b",
    re.I,
)
# Claude must never judge an ID or a selfie: the Ezina team does that.
_IDENTITY_JUDGEMENT = re.compile(
    r"\b(id|document|card|selfie|photo)\b.{0,30}\b(is|looks|seems|appears)\b.{0,15}"
    r"\b(genuine|real|fake|forged|valid|authentic|fraud\w*)\b",
    re.I,
)
# Saying a selfie does or does not match the ID is only allowed when Python supplied the face-check result.
_FACE_MATCH_CLAIM = re.compile(r"\b(selfie|face|photo)\b.{0,30}\b(does not match|doesn't match|matches|match)\b", re.I)
_LONG_NUMBER = re.compile(r"\d(?:[ -]?\d){8,}")  # never repeat an ID number (or any long number)
_TYPED_COORDS_ASK = re.compile(r"\b(type|enter|write|send)\b.{0,30}\b(gps|coordinates|latitude|longitude)\b", re.I)

# crude "asking for X" detector, used only when Python already holds the farmer's name
_ASKS_NAME = re.compile(r"\b(your (full )?name|may i know your name|what is your name)\b", re.I)


def check_reply(
    text: str, known_name: str | None = None, *, status_facts_supplied: bool = False, face_result_supplied: bool = False
) -> tuple[bool, str]:
    """Return (ok, reason)."""
    if not text or not text.strip():
        return False, "empty"
    if len(text) > MAX_REPLY_CHARS:
        return False, "too_long"
    if text.count("\n") > 8:
        return False, "too_many_lines"
    if not status_facts_supplied and _VERIFICATION_CLAIM.search(text):
        return False, "claims_verification"
    if _PROMISES.search(text):
        return False, "promises_buyers_or_income"
    if _SENSITIVE_ASK.search(text):
        return False, "asks_sensitive_data"
    if _IDENTITY_JUDGEMENT.search(text):
        return False, "judges_identity_document"
    if not face_result_supplied and _FACE_MATCH_CLAIM.search(text):
        return False, "judges_identity_document"
    if _LONG_NUMBER.search(text):
        return False, "repeats_long_number"
    if _TYPED_COORDS_ASK.search(text):
        return False, "asks_typed_coordinates"
    if re.search(r"^\s*#{1,6}\s", text, re.M) or re.search(r"^\s*\|.*\|\s*$", text, re.M):
        return False, "markdown_headers_or_tables"
    if known_name and _ASKS_NAME.search(text) and "?" in text:
        return False, "asks_collected_full_name"
    return True, "ok"
