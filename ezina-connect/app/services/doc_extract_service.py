"""ID name check, reading side: one OCR call (AWS Rekognition DetectText, through ezina_id_verify), then two layers.

Layer 1 (always, any country): every word the OCR read is kept **in memory only** (`NameExtraction.ocr_words`) for the
layout-free token match in `name_match.token_match`. Layer 2 (when the layout is known): the printed name field, read
first with the labels of the farmer's ID in ezina_domain/config/countries.yaml (`name_labels`), then with the
ezina_id_verify reader of its `verify_doc_type` (Aadhaar layout, passport MRZ, ...), on the same OCR lines (no second
AWS call). Finding no label never fails anything: Layer 1 decides then.

OCR text, ID numbers and images are never stored or logged here; the caller logs counts and a masked name only. The
package retries AWS errors itself, so nothing is retried here.

Outcomes (every exception is caught here):
    OCR read enough text           -> PENDING   (`name` = Layer 2's name or None; the caller compares)
    OCR read (almost) nothing      -> ERROR     reason "ocr_too_little_text" (flagged for operations, never blocks)
    UnsupportedFile                -> NOT_FOUND, `unsupported_file` set (the farmer is asked for a clear photo)
    RekognitionServiceError, other -> ERROR     (the farmer is not blocked; flagged for operations review)
    check switched off             -> SKIPPED
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any

from ezina_id_verify import RekognitionServiceError, UnsupportedDocType, UnsupportedFile, extract_name
from ezina_id_verify.config import DocumentSpec, LabelSpec, load_documents
from ezina_id_verify.images import prepare_image
from ezina_id_verify.name.labels import extract_label_name
from ezina_id_verify.name.ocr import OcrLine, RekognitionOcr
from ezina_id_verify.name.rules import StopWords

from app.config import Settings
from app.enums import NameCheckStatus
from app.services import name_match
from app.workflows import identity_flow

log = logging.getLogger("ezina.identity")

MIN_OCR_WORDS = 4  # fewer readable words than this: the OCR failed in practice (a blank, dark or blurred photo)


@dataclass
class NameExtraction:
    status: NameCheckStatus
    name: str | None = None  # Layer 2: the printed name field, when found
    method: str | None = None  # "config_label" | "mrz" | "label" | "layout" | "llm"
    confidence: float | None = None  # 0-1
    reason: str | None = None  # safe to log: no names, no OCR text
    unsupported_file: bool = False  # the image was not a usable JPEG/PNG: ask for a new photo
    ocr_words: list[str] = field(default_factory=list)  # Layer 1 input, memory only: never stored, never logged
    ocr_lines: int = 0
    image_bytes: int = 0
    width: int | None = None
    height: int | None = None
    ms: int = 0


class _Lines:
    """An OCR provider that returns lines already read (so Layer 2 never calls AWS a second time)."""

    def __init__(self, lines: list[OcrLine]):
        self.lines = lines

    async def read_lines(self, image: bytes) -> list[OcrLine]:
        return self.lines


class DocExtractService:
    def __init__(self, settings: Settings, ocr: Any | None = None):
        self.s = settings
        self.ocr = ocr  # anything with `async read_lines(image)`; None: Rekognition DetectText

    @property
    def available(self) -> bool:
        return bool(self.s.doc_extract_enabled)

    async def aclose(self) -> None:  # nothing to close (kept for the container's shutdown)
        return None

    async def read(self, *, country: str | None, id_document_type: str | None, data: bytes) -> NameExtraction:
        """OCR the stored ID front once and run Layer 2 on its lines. Never raises."""
        if not self.available:
            return NameExtraction(NameCheckStatus.SKIPPED, reason="off")
        started = time.monotonic()
        out = NameExtraction(NameCheckStatus.ERROR, image_bytes=len(data or b""))
        try:
            prepared = await asyncio.to_thread(prepare_image, data)
            out.width, out.height = prepared.width, prepared.height
            lines = await (self.ocr or RekognitionOcr()).read_lines(prepared.data)
        except UnsupportedFile:
            out.status, out.reason, out.unsupported_file = NameCheckStatus.NOT_FOUND, "unsupported_file", True
            return self._done(out, started)
        except RekognitionServiceError as e:
            out.reason = str(getattr(e, "code", None) or "rekognition_error")[:100]
            return self._done(out, started)
        except Exception as e:  # NoCredentialsError, a wrong region, ...: never block the farmer
            out.reason = type(e).__name__
            return self._done(out, started)
        out.ocr_lines = len(lines)
        out.ocr_words = [w for line in lines for w in name_match.words(line.text)]
        if sum(1 for w in out.ocr_words if re.search(r"[A-Z]{2}", w)) < MIN_OCR_WORDS:
            out.reason = "ocr_too_little_text"
            return self._done(out, started)
        out.status = NameCheckStatus.PENDING
        spec = identity_flow.extraction_for(country, id_document_type)
        try:
            self._layer2(out, spec, lines)
            if out.name is None and spec is not None and spec.verify_doc_type:
                await self._package_reader(out, spec.verify_doc_type, data, lines)
        except Exception as e:  # Layer 2 is a refinement: Layer 1 still decides
            log.warning("name check: printed-name reading failed", extra={"reason": type(e).__name__})
        return self._done(out, started)

    @staticmethod
    def _layer2(out: NameExtraction, spec: identity_flow.IdType | None, lines: list[OcrLine]) -> None:
        """The name next to / below the labels configured for this ID in countries.yaml."""
        if spec is None or not spec.name_labels:
            return
        docs = load_documents()
        doc = DocumentSpec(strategies=["label"], labels=LabelSpec(**spec.name_labels))
        found = extract_label_name(lines, doc, docs.defaults, StopWords.build(docs.defaults, doc))
        name = " ".join((found.full_name if found else "").split()) if found else ""
        if not name and found and (found.given_names or found.surname):
            name = " ".join(p for p in (found.given_names, found.surname) if p)
        if name:
            out.name, out.method = name.upper(), "config_label"
            out.confidence = round(min(found.ocr_confidence or 90.0, 100.0) / 100 * 0.9, 4)

    @staticmethod
    async def _package_reader(out: NameExtraction, doc_type: str, data: bytes, lines: list[OcrLine]) -> None:
        """ezina_id_verify's own reader for this document (Aadhaar above the DOB line, the passport MRZ, ...)."""
        try:
            result = await extract_name(doc_type, data, ocr=_Lines(lines))
        except UnsupportedDocType:
            log.warning("name check: unknown verify_doc_type in countries.yaml", extra={"doc_type": doc_type})
            return
        name = " ".join((result.full_name or "").split())
        if result.found and name:
            out.name, out.method, out.confidence = name, result.method, result.confidence

    @staticmethod
    def _done(out: NameExtraction, started: float) -> NameExtraction:
        out.ms = round((time.monotonic() - started) * 1000)
        return out
