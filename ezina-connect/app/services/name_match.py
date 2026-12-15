"""Name comparison for the ID name check. Pure Python, no I/O, unit-tested.

Compares the name the farmer gave with the name read from the ID. Tolerant of word order, middle names, initials
("J. Mokoena" vs "John Mokoena"), titles, accents and small spelling differences. The result is advisory input for the
operations team: it never verifies a farmer.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from rapidfuzz import fuzz
from rapidfuzz.distance import Levenshtein

from app.enums import NameCheckStatus

TITLES = {
    "mr", "mrs", "ms", "miss", "mx", "dr", "prof", "sir", "madam", "mister", "late", "shri", "sri", "smt",
    "kumari", "kum", "shrimati", "rra", "mma", "mme",
}


def normalise(name: str | None) -> str:
    """Lowercase, no accents, no punctuation, no titles, single spaces."""
    text = unicodedata.normalize("NFKD", name or "")
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    text = re.sub(r"[^a-z0-9\s]", " ", text)  # "J.", "O'Neil", "Mokoena-Dube" -> separate tokens
    return " ".join(t for t in text.split() if t not in TITLES)


def _expand_initials(a: list[str], b: list[str]) -> list[str]:
    """Replace each single-letter token of `a` by an unused token of `b` that starts with that letter."""
    used: set[int] = set()
    out: list[str] = []
    for tok in a:
        if len(tok) == 1:
            for i, other in enumerate(b):
                if i not in used and len(other) > 1 and other.startswith(tok):
                    used.add(i)
                    tok = other
                    break
        out.append(tok)
    return out


def score(given: str | None, on_id: str | None) -> float:
    """0-100 similarity of two names (0 when either has nothing to compare)."""
    a, b = normalise(given).split(), normalise(on_id).split()
    if not a or not b:
        return 0.0
    a2, b2 = _expand_initials(a, b), _expand_initials(b, a)
    sa_, sb_ = " ".join(a2), " ".join(b2)
    best = fuzz.token_sort_ratio(sa_, sb_)
    # token_set_ratio ignores extra words (middle names), but a lone given name must not match any longer name
    if min(len(set(a2)), len(set(b2))) >= 2:
        best = max(best, fuzz.token_set_ratio(sa_, sb_))
    return round(float(best), 2)


def compare(given: str | None, on_id: str | None, *, threshold: float = 90, partial: float = 75) -> tuple[NameCheckStatus, float]:
    """(status, score): MATCHED >= threshold, PARTIAL >= partial, else MISMATCH; NOT_FOUND if the ID gave no name."""
    if not normalise(on_id):
        return NameCheckStatus.NOT_FOUND, 0.0
    s = score(given, on_id)
    if s >= threshold:
        return NameCheckStatus.MATCHED, s
    if s >= partial:
        return NameCheckStatus.PARTIAL, s
    return NameCheckStatus.MISMATCH, s


# ---------------------------------------------------------------------- Layer 1: tokens over all the OCR text
# Works on any card layout and any country: the farmer's name tokens are looked up among every word the OCR read, in
# any order, allowing one OCR error in tokens of 5+ letters ("WANJLRU" for "WANJIRU").
FUZZY_MIN_LEN = 5
MAX_EDITS = 1


def words(text: str | None) -> list[str]:
    """Uppercase, no accents, no punctuation, single words."""
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(c for c in text if not unicodedata.combining(c)).upper()
    return re.sub(r"[^A-Z0-9\s]", " ", text).split()


def name_tokens(name: str | None) -> list[str]:
    """The farmer's name as tokens to look for: no titles (MR, MRS, DR...), no initials, no repeats."""
    out: list[str] = []
    for w in words(name):
        if len(w) > 1 and w.lower() not in TITLES and not w.isdigit() and w not in out:
            out.append(w)
    return out


def _found(token: str, ocr: set[str]) -> bool:
    if token in ocr:
        return True
    if len(token) < FUZZY_MIN_LEN:
        return False
    return any(abs(len(w) - len(token)) <= MAX_EDITS and Levenshtein.distance(token, w, score_cutoff=MAX_EDITS) <= MAX_EDITS
               for w in ocr)


@dataclass(frozen=True)
class TokenMatch:
    status: NameCheckStatus
    score: float  # 0-100: tokens found / tokens of the farmer's name
    found: tuple[str, ...] = ()
    total: int = 0


def token_match(given: str | None, ocr_words: list[str] | None) -> TokenMatch:
    """MATCHED: every token found (or at least 2 when the name has 3 or more); PARTIAL: at least one; MISMATCH: none,
    though the OCR text was readable; ERROR: no OCR text (or no name to look for)."""
    tokens = name_tokens(given)
    ocr = {w for w in (ocr_words or []) if len(w) > 1}
    if not ocr or not tokens:
        return TokenMatch(NameCheckStatus.ERROR, 0.0, (), len(tokens))
    hit = tuple(t for t in tokens if _found(t, ocr))
    score = round(100.0 * len(hit) / len(tokens), 2)
    if len(hit) == len(tokens) or (len(tokens) >= 3 and len(hit) >= 2):
        status = NameCheckStatus.MATCHED
    elif hit:
        status = NameCheckStatus.PARTIAL
    else:
        status = NameCheckStatus.MISMATCH
    return TokenMatch(status, score, hit, len(tokens))


_RANK = {NameCheckStatus.MATCHED: 3, NameCheckStatus.PARTIAL: 2, NameCheckStatus.MISMATCH: 1}


def best(*statuses: NameCheckStatus | None) -> NameCheckStatus | None:
    """The strongest of the layers' results (MATCHED > PARTIAL > MISMATCH); None if none compared."""
    ranked = [s for s in statuses if s in _RANK]
    return max(ranked, key=_RANK.__getitem__) if ranked else None


def mask_name(name: str | None) -> str:
    """For logs only: "MARY KAMAU" -> "M*** K****"."""
    return " ".join(w[0] + "*" * (len(w) - 1) for w in words(name)) or "-"
