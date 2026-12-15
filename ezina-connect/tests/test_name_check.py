"""ID name check: the ezina_id_verify integration, the config, name matching and the farmer-facing flow.

ezina_id_verify.extract_name is mocked (AWS is never called). The name read from an ID is sensitive: these tests also
prove it never reaches a log, a farmer message or a Claude prompt.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import uuid

import pytest
from ezina_id_verify import NameResult, RekognitionServiceError, UnsupportedDocType, UnsupportedFile  # noqa: F401

from app.config import Settings
from app.enums import NameCheckStatus
from app.models import IdentityDocument
from app.services import doc_extract_service
from app.services.doc_extract_service import DocExtractService
from app.workflows import identity_flow
from ezina_domain import countries
from ezina_id_verify.name.ocr import OcrLine
from app.workflows import messages as M
from tests.conftest import make_image

ID_NAME = "Mokoena Thabo Zuma"  # a distinctive name "printed on the ID": must never leak


# ------------------------------------------------------------------ the mocked OCR and ezina_id_verify.extract_name
def found(doc_type: str, name: str, **over) -> NameResult:
    """A NameResult with only full_name set (given_names / surname stay None, as for most documents)."""
    base = dict(doc_type=doc_type, found=True, full_name=name, method="label", confidence=0.85, warnings=[])
    return NameResult(**{**base, **over})


def not_found(doc_type: str) -> NameResult:
    return NameResult(doc_type=doc_type, found=False, confidence=0.0, warnings=["name_not_found"])


def lines(*texts: str) -> list[OcrLine]:
    return [OcrLine(text=t, confidence=99.0, top=0.1 + i * 0.08, left=0.1, height=0.05) for i, t in enumerate(texts)]


class ExtractMock:
    """Stands in for AWS: the OCR (DetectText) and ezina_id_verify.extract_name (the printed-name reader).

    The OCR answers a card with no field labels carrying the current name (or `ocr_text` when set); an Exception at the
    head of `script` is raised by the OCR. The reader answers from `script`, else the current name."""

    def __init__(self):
        self.requests: list[tuple[str, bytes]] = []  # (doc_type, id_image) per printed-name reader call
        self.ocr_calls: list[bytes] = []  # one per AWS DetectText call
        self.script: list = []  # NameResult | Exception | callable(doc_type) -> NameResult, popped first
        self.default: NameResult | None = None  # None: the name below, with the doc_type that was asked for
        self.ocr_text: list[str] | None = None
        self.delay = 0.0
        self._name = ID_NAME

    async def read_lines(self, image: bytes) -> list[OcrLine]:
        self.ocr_calls.append(image)
        if self.script and isinstance(self.script[0], Exception):
            raise self.script.pop(0)
        if self.ocr_text is not None:
            return lines(*self.ocr_text)
        return lines("REPUBLIC OF EXAMPLE", "IDENTITY CARD", self._name.upper(), "01 01 1980 M", "SIGNATURE")

    async def __call__(self, doc_type: str, image: bytes, *, ocr=None) -> NameResult:
        self.requests.append((doc_type, image))
        if self.delay:
            await asyncio.sleep(self.delay)
        item = self.script.pop(0) if self.script else (self.default or found(doc_type, self._name))
        if isinstance(item, Exception):
            raise item
        return item(doc_type) if callable(item) else item

    def name(self, value: str) -> None:
        self._name, self.default = value, None


@pytest.fixture
def make_service(monkeypatch):
    def factory(**overrides) -> tuple[DocExtractService, ExtractMock]:
        mock = ExtractMock()
        monkeypatch.setattr(doc_extract_service, "extract_name", mock)
        settings = Settings(**{"_env_file": None, "doc_extract_enabled": True, **overrides})
        return DocExtractService(settings, ocr=mock), mock

    return factory


@pytest.fixture
def api(env, monkeypatch):
    """The running app with the name check switched on and AWS mocked."""
    mock = ExtractMock()
    monkeypatch.setattr(doc_extract_service, "extract_name", mock)
    s = env.c.settings
    s.doc_extract_enabled = True
    env.c.doc_extract = DocExtractService(s, ocr=mock)
    return mock


async def to_passport(env, *, send_photo: bool = True):
    """Registration up to the ID step (the test number is Botswanan: the Omang, the main ID, is asked for first; the
    farmer is "John Kamau"). The name keeps its old meaning in these tests: "the ID front is sent"."""
    await env.register_until("address")
    if send_photo:
        await env.identity_image()


async def draft(env) -> dict:
    return await env.answers()


async def docs(env, *where):
    return await env.all(IdentityDocument, *where)


async def front(env) -> IdentityDocument:
    rows = [d for d in await docs(env) if d.kind == "ID_FRONT"]
    return rows[-1]


IMAGE = make_image((900, 600))


# ------------------------------------------------------------------ 1. the reading side: one OCR call, two layers
@pytest.mark.parametrize("country,code,doc_type", [
    ("ZM", "PASSPORT", "passport"), ("IN", "AADHAAR_MASKED", "aadhaar"), ("IN", "PAN", "pan"),
    ("IN", "VOTER_ID", "voter_id"), ("IN", "DRIVING_LICENCE", "driving_licence"), ("BW", "OMANG", "botswana_omang"),
    ("KE", "KENYA_ID", "kenya_id"), ("ZM", "ZAMBIA_NRC", "generic_id"), ("BW", "DRIVING_LICENCE", "generic_id"),
])
async def test_each_id_is_read_once_and_its_own_reader_gets_the_same_lines(make_service, country, code, doc_type):
    svc, mock = make_service()
    out = await svc.read(country=country, id_document_type=code, data=IMAGE)
    assert len(mock.ocr_calls) == 1 and mock.requests == [(doc_type, IMAGE)]  # one AWS call; the reader reuses it
    assert out.status == NameCheckStatus.PENDING and out.name == ID_NAME and out.method == "label"
    assert "MOKOENA" in out.ocr_words and out.ocr_lines == 5 and (out.width, out.height) == (900, 600)


@pytest.mark.parametrize("country,code", [("IN", "KCC"), ("ZM", None), ("ZM", "NOPE"), ("XX", "GENERIC_ID")])
async def test_an_id_without_a_reader_still_gets_the_all_text_words(make_service, country, code):
    svc, mock = make_service()
    out = await svc.read(country=country, id_document_type=code, data=IMAGE)
    assert len(mock.ocr_calls) == 1 and out.status == NameCheckStatus.PENDING and "ZUMA" in out.ocr_words
    if code != "GENERIC_ID":
        assert mock.requests == [] and out.name is None


async def test_switched_off_is_skipped_without_calling_aws(make_service):
    svc, mock = make_service(doc_extract_enabled=False)
    out = await svc.read(country="ZM", id_document_type="ZAMBIA_NRC", data=IMAGE)
    assert out.status == NameCheckStatus.SKIPPED and mock.ocr_calls == [] and mock.requests == []


async def test_the_configured_labels_are_read_before_the_package_reader(make_service):
    svc, mock = make_service()
    mock.ocr_text = ["REPUBLIC OF ZAMBIA", "NATIONAL REGISTRATION CARD", "NAME", "MWILA CHANDA BANDA", "SEX M"]
    out = await svc.read(country="ZM", id_document_type="ZAMBIA_NRC", data=IMAGE)
    assert out.name == "MWILA CHANDA BANDA" and out.method == "config_label" and mock.requests == []


async def test_no_label_and_no_name_from_the_reader_leaves_layer_2_empty(make_service):
    svc, mock = make_service()
    mock.default = not_found("kenya_id")
    out = await svc.read(country="KE", id_document_type="KENYA_ID", data=IMAGE)
    assert out.status == NameCheckStatus.PENDING and out.name is None and "THABO" in out.ocr_words


@pytest.mark.parametrize("failure,status,unsupported,reason", [
    (RekognitionServiceError("AWS failed", "ThrottlingException"), NameCheckStatus.ERROR, False, "ThrottlingException"),
    (RekognitionServiceError("denied", "AccessDeniedException"), NameCheckStatus.ERROR, False, "AccessDeniedException"),
    (RuntimeError("NoCredentials"), NameCheckStatus.ERROR, False, "RuntimeError"),
])
async def test_ocr_failures_become_statuses_and_never_reach_the_caller(make_service, failure, status, unsupported, reason):
    svc, mock = make_service()
    mock.script = [failure]
    out = await svc.read(country="ZM", id_document_type="ZAMBIA_NRC", data=IMAGE)
    assert (out.status, out.unsupported_file, out.reason) == (status, unsupported, reason) and out.ocr_words == []


async def test_a_file_that_is_not_an_image_is_unsupported_without_calling_aws(make_service):
    svc, mock = make_service()
    out = await svc.read(country="ZM", id_document_type="ZAMBIA_NRC", data=b"not an image")
    assert (out.status, out.unsupported_file, out.reason) == (NameCheckStatus.NOT_FOUND, True, "unsupported_file")
    assert mock.ocr_calls == []


@pytest.mark.parametrize("text", [[], ["*"], ["ID", "12345678"]])
async def test_too_little_ocr_text_is_an_error(make_service, text):
    svc, mock = make_service()
    mock.ocr_text = text
    out = await svc.read(country="ZM", id_document_type="ZAMBIA_NRC", data=IMAGE)
    assert out.status == NameCheckStatus.ERROR and out.reason == "ocr_too_little_text"


async def test_a_failing_package_reader_leaves_the_all_text_check(make_service):
    svc, mock = make_service()
    mock.default = None
    mock.script = [lambda doc_type: (_ for _ in ()).throw(RuntimeError("bad documents.yaml"))]
    out = await svc.read(country="IN", id_document_type="AADHAAR_MASKED", data=IMAGE)
    assert out.status == NameCheckStatus.PENDING and out.name is None and out.ocr_words


# ------------------------------------------------------------------ 2. per-country ID documents (countries.yaml)
def test_each_country_lists_its_ids_main_one_first():
    first = {c: identity_flow.id_types(c)[0] for c in ("ZM", "KE", "BW", "IN")}
    assert {c: t.name for c, t in first.items()} == {
        "ZM": "National Registration Card (NRC)", "KE": "National ID card (including the Maisha card)",
        "BW": "National Identity Card (Omang)", "IN": "Aadhaar card"}
    assert [t.code for t in identity_flow.id_types("ZM")] == ["ZAMBIA_NRC", "PASSPORT", "DRIVING_LICENCE"]
    assert identity_flow.find_type("IN", "KCC").verify_doc_type is None


def test_a_country_without_ids_gets_the_generic_photo_id_and_a_warning(caplog):
    identity_flow._warned.discard("XX")
    with caplog.at_level(logging.WARNING, logger="ezina.identity"):
        types = identity_flow.id_types("XX")
    assert [t.code for t in types] == ["GENERIC_ID"] and "government-issued photo ID" in types[0].name
    assert "no ID documents configured" in caplog.text
    assert [t.code for t in identity_flow.id_types(None)] == ["GENERIC_ID"]


def test_every_verify_doc_type_in_the_config_is_one_ezina_id_verify_knows():
    from ezina_id_verify.config import load_documents

    known = set(load_documents().doc_types)
    for c in countries.all_countries():
        for t in c.id_documents:
            assert t.verify_doc_type is None or t.verify_doc_type in known, (c.code, t.code)
    assert countries.generic_id_document().verify_doc_type in known


def test_name_labels_are_validated_with_a_clear_message():
    raw = {"default": "ZM", "farmer_fallback": "ZM", "generic_id_document": {"code": "G", "name": "Photo ID"},
           "countries": [dict(code="ZM", name="Zambia", calling_code="260", currency={"code": "ZMW", "symbol": "K"},
                              timezone="Africa/Lusaka", id_documents=[{"code": "NRC", "name": "NRC",
                                                                       "name_labels": {"given_names": ["first"]}}])]}
    with pytest.raises(countries.ConfigError, match="name_labels"):
        countries.parse(raw)


_STD_RECORD_FIELDS = set(logging.makeLogRecord({}).__dict__) | {"message", "asctime"}  # timing floats are noise


def app_log_text(caplog) -> str:
    """Everything the app itself logged (message and structured fields); SQL driver debug output is not ours."""
    return " ".join(
        f"{r.getMessage()} {sorted((k, v) for k, v in r.__dict__.items() if k not in _STD_RECORD_FIELDS)}"
        for r in caplog.records if r.name.startswith("ezina")
    )


# ------------------------------------------------------------------ 3. name matching
@pytest.mark.parametrize("failure", [
    RekognitionServiceError("AWS failed", "ThrottlingException"), RekognitionServiceError("denied", "AccessDeniedException"),
    RuntimeError("anything else"),
])
async def test_failure_does_not_block_the_farmer(env, api, failure):
    api.script = [failure] * 3
    await to_passport(env)
    assert len(api.ocr_calls) == 1 and api.requests == []  # not retried here: ezina_id_verify retries AWS errors
    d = await front(env)
    assert d.name_check_status == "ERROR" and d.extracted_name is None and d.name_checked_at is not None
    assert d.name_extract_method is None and d.name_extract_confidence is None
    assert await env.step() == "COLLECT_SELFIE"
    assert "doesn't match" not in " ".join(env.graph.texts()) and M.NAME_NOT_READ in env.graph.texts()[-1]
    assert (await draft(env))["id_front_doc"] == str(d.id)


HOLD = "Thank you! Checking your ID, this takes a few seconds…"


async def test_the_farmer_is_told_the_id_is_being_checked_before_the_result(env, api):
    api.name("John Kamau")
    await to_passport(env)
    texts = env.graph.texts()
    assert texts.count(HOLD) == 1 and texts.index(HOLD) < len(texts) - 1  # before the real reply
    assert (await front(env)).name_check_status == "MATCHED"


async def test_no_checking_message_when_the_check_is_off(env, api):
    env.c.settings.doc_extract_enabled = False
    await to_passport(env)
    assert api.requests == [] and HOLD not in env.graph.texts()


# ------------------------------------------------------------------ 6. flow: the farmer's choices
async def test_change_my_name_updates_the_name_and_reruns_the_check_on_the_stored_id(env, api):
    await to_passport(env)
    await env.button("name_change", "Change my name")
    assert env.graph.texts()[-1] == "Please type your full name exactly as it is written on your ID."
    await env.text(ID_NAME)  # a name typed as written on the ID: no Claude call needed
    assert len(api.ocr_calls) == 2  # the stored ID is read again for the new name (nothing else is kept)
    d = await front(env)
    assert d.name_check_status == "MATCHED" and d.name_check_attempts == 1
    dr = await draft(env)
    assert dr["full_name"] == ID_NAME and dr["id_front_doc"] == str(d.id) and not dr["name_choice_pending"]
    assert await env.step() == "COLLECT_SELFIE"


async def test_a_new_name_that_still_does_not_match_offers_the_buttons_again(env, api):
    await to_passport(env)
    await env.button("name_change")
    await env.text("Peter Dlamini")
    assert env.graph.last_buttons() == ["name_change", "id_reupload"]
    assert "(Peter Dlamini)" in env.graph.texts()[-1]
    assert (await front(env)).name_check_attempts == 2 and len(api.ocr_calls) == 2


async def test_an_invalid_new_name_is_asked_for_again(env, api):
    await to_passport(env)
    await env.button("name_change")
    await env.text("12345 <>")
    assert "doesn't look like a name" in env.graph.texts()[-1]
    assert (await draft(env))["name_awaiting"] is True
    await env.text(ID_NAME)
    assert (await front(env)).name_check_status == "MATCHED"


async def test_upload_another_id_supersedes_the_old_one_and_checks_the_new_one(env, api):
    await to_passport(env)
    first = await front(env)
    await env.button("id_reupload", "Upload another ID")
    assert await env.step() == "COLLECT_ID_DOCUMENT" and "which ID" in env.graph.texts()[-1]  # which ID, then a photo
    assert await docs(env, IdentityDocument.id == first.id) == []  # the old ID is deleted, not kept
    api.name("John Kamau")  # the next ID carries the farmer's name
    await env.identity_image()
    assert len(api.requests) == 2  # the new document is sent to the API
    second = await front(env)
    assert second.id != first.id and second.name_check_status == "MATCHED"
    assert await env.step() == "COLLECT_SELFIE"
    assert (await draft(env))["name_check_attempts"] == 1  # the earlier mismatch still counts


async def test_free_text_deterministic_phrases_need_no_claude(env, api):
    await to_passport(env)
    calls = len(env.claude.contexts)
    await env.text("change my name")
    assert (await draft(env))["name_awaiting"] is True
    await env.text("Peter Dlamini")
    await env.text("Upload another ID")
    assert not (await draft(env))["name_choice_pending"] and len(env.claude.contexts) == calls  # no model call at all


async def test_other_free_text_shows_the_two_buttons_again(env, api):
    await to_passport(env)
    await env.text(f"my name is {ID_NAME}")  # not one of the two choices: no Claude, the buttons again
    await env.text("hello?")
    assert env.claude.contexts == []
    assert env.graph.last_buttons() == ["name_change", "id_reupload"]
    assert (await draft(env))["name_choice_pending"]


async def test_stop_is_still_honoured_while_the_choice_is_open(env, api):
    await to_passport(env)
    await env.text("cancel")
    assert env.graph.last_buttons() == [M.BTN_CANCEL_YES, M.BTN_CANCEL_NO]


async def test_photo_or_other_buttons_while_the_choice_is_open_show_the_choice_again(env, api):
    await to_passport(env)
    await env.identity_image()
    assert env.graph.last_buttons() == ["name_change", "id_reupload"] and len(api.requests) == 1
    await env.button("selfie_new", "Take a new selfie")  # a stale button from another step
    assert env.graph.last_buttons() == ["name_change", "id_reupload"]
    assert not (await draft(env))["id_deferred"]


async def test_stale_choice_buttons_are_ignored_when_nothing_is_pending(env, api):
    api.name("John Kamau")
    await to_passport(env)
    await env.button("name_change")
    assert await env.step() == "COLLECT_SELFIE" and not (await draft(env))["name_awaiting"]


# ------------------------------------------------------------------ 7. attempt limit
async def test_after_the_maximum_attempts_the_team_reviews_and_the_flow_continues(env, api):
    await to_passport(env)  # attempt 1
    await env.button("name_change")
    await env.text("Peter Dlamini")  # attempt 2
    await env.button("id_reupload")
    await env.identity_image()  # attempt 3: stop asking
    texts = env.graph.texts()
    assert "Ezina team will review your ID" in texts[-2] or "Ezina team will review your ID" in texts[-1]
    dr = await draft(env)
    assert dr["id_needs_help"] and not dr["name_choice_pending"] and dr["id_front_doc"] is None
    assert await env.step() == "COLLECT_SELFIE"
    row = await front(env)
    assert row.name_check_status == "MISMATCH" and row.name_check_attempts == 3 and row.extracted_name == ID_NAME
    await env.identity_image()  # selfie
    await env.button("review_submit", "Submit")
    f = await env.farmer()
    assert f.id_document_status == "NEEDS_HELP" and f.status == "pending_review"


async def test_attempt_limit_is_configurable(env, api):
    env.c.settings.name_check_max_attempts = 1
    await to_passport(env)
    assert (await draft(env))["id_needs_help"] and await env.step() == "COLLECT_SELFIE"


# ------------------------------------------------------------------ 8. privacy and Claude
async def test_extracted_name_never_reaches_logs_claude_or_farmer_messages(env, api, caplog):
    with caplog.at_level(logging.DEBUG, logger="ezina"):
        await to_passport(env)
        await env.text("hello?")
        await env.button("name_change")
        await env.text("Peter Dlamini")
    assert env.claude.contexts == []  # the registration never calls Claude
    for secret in (ID_NAME, "UHN8691735", "Niranjan Behera"):
        assert secret not in app_log_text(caplog)
        assert secret not in " ".join(env.graph.texts())
        assert secret not in json.dumps((await draft(env)))


async def test_the_id_row_keeps_the_extracted_name_and_the_result_for_the_ops_review(env, api):
    await to_passport(env)
    ident = await front(env)
    assert ident.extracted_name == ID_NAME and ident.name_check_status == "MISMATCH"
    assert ident.name_match_score is not None and ident.name_check_attempts == 1


async def test_the_check_never_verifies_a_farmer(env, api):
    api.name("John Kamau")
    await to_passport(env)
    await env.identity_image()
    await env.button("review_submit", "Submit")
    f = await env.farmer()
    assert f.status == "pending_review" and f.name_match_status == "MATCHED"  # advisory: Ops still decide


# ------------------------------------------------------------------ 8b. the Rekognition integration in the flow
async def test_the_main_id_of_the_farmers_country_is_passed_to_its_reader(env, api):
    doc_type = "botswana_omang"  # the test number is Botswanan: the Omang, not a Kenyan ID
    api.name("John Kamau")
    await env.register_until("address")
    await env.identity_image()
    (row,) = [d for d in await docs(env) if d.kind == "ID_FRONT"]
    stored = await env.c.identity.storage.get(row.storage_key)
    assert api.requests == [(doc_type, stored)] and api.ocr_calls  # the stored ID front's bytes, nothing else
    assert row.name_check_status == "MATCHED"


async def test_a_file_the_package_cannot_read_is_recorded_as_error_and_the_flow_continues(env, api):
    api.script = [UnsupportedFile("not a JPEG/PNG")]
    await to_passport(env)
    d = await front(env)
    assert d.status == "ACCEPTED" and d.name_check_status == "ERROR"  # flagged for the Ops review, never blocks
    assert await env.step() == "COLLECT_SELFIE" and M.NAME_NOT_READ in env.graph.texts()[-1]


async def test_an_unknown_reader_leaves_the_all_text_check_and_the_flow_continues(env, api):
    api.default = None
    api.script = [lambda doc_type: (_ for _ in ()).throw(UnsupportedDocType("not in ezina_id_verify"))]
    api.name("John Kamau")
    await to_passport(env)
    d = await front(env)
    assert d.name_check_status == "MATCHED" and d.extracted_name is None  # Layer 1 alone
    assert d.name_match_detail["decided_by"] == "all_text" and d.name_match_detail["tokens_matched"] == ["JOHN", "KAMAU"]
    assert await env.step() == "COLLECT_SELFIE"
    assert (await draft(env))["id_front_doc"] == str(d.id)


async def test_an_id_the_ocr_cannot_read_is_recorded_as_error_and_does_not_block(env, api):
    api.ocr_text = ["*"]  # DetectText found (almost) nothing
    await to_passport(env)
    d = await front(env)
    assert d.status == "ACCEPTED" and d.name_check_status == "ERROR" and d.extracted_name is None
    assert await env.step() == "COLLECT_SELFIE"  # no request for a clearer photo
    assert "clearer photo" not in env.graph.texts()[-1] and M.NAME_NOT_READ in env.graph.texts()[-1]
    await env.identity_image()  # selfie
    await env.button("review_submit", "Submit")
    f = await env.farmer()
    assert f.status == "pending_review" and f.name_match_status == "ERROR" and f.id_document_status == "RECEIVED"


@pytest.mark.parametrize("mime,data,message", [
    ("application/pdf", b"%PDF-1.4 x", "I couldn't open that file"),  # a PDF without a page
    ("image/gif", b"GIF89a" + b"\x00" * 64, M.ID_SEND_PHOTO),  # really a GIF
    ("image/jpeg", b"%!PS-Adobe-3.0 not a jpeg", M.ID_SEND_PHOTO),  # claims JPEG; the bytes say otherwise
])
async def test_a_file_that_is_not_an_image_or_pdf_at_the_id_step_asks_for_a_photo(env, api, mime, data, message):
    await env.register_until("address")
    await env.document(mime=mime, data=data)
    assert env.graph.texts()[-1].startswith(message)
    assert [d for d in await docs(env)] == [] and api.requests == []  # nothing stored, nothing sent to the package
    assert (await draft(env))["id_attempts"] == 1 and await env.step() == "COLLECT_ID_DOCUMENT"


async def test_a_webp_id_is_stored_as_png_for_the_name_check(env, api):
    api.name("John Kamau")
    await env.register_until("address")
    await env.document(mime="image/webp", data=make_image((1012, 638), "WEBP"))
    d = await front(env)
    assert d.mime_type == "image/png" and d.name_check_status == "MATCHED"


@pytest.mark.parametrize("mime", ["image/jpeg", "image/png"])
async def test_a_jpeg_or_png_sent_as_a_document_is_accepted_at_the_id_step(env, api, mime):
    api.name("John Kamau")
    await env.register_until("address")
    await env.document(mime=mime)
    assert await env.step() == "COLLECT_SELFIE" and (await front(env)).mime_type == mime


async def test_an_id_photo_message_is_unaffected_by_the_pdf_rule(env, api):
    api.name("John Kamau")
    await to_passport(env)
    assert (await front(env)).name_check_status == "MATCHED"


async def test_the_id_row_records_how_the_name_was_read(env, api):
    await to_passport(env)
    ident = await front(env)
    assert ident.name_extract_method == "label" and float(ident.name_extract_confidence) == 0.85


async def test_a_photo_whose_name_was_not_found_is_kept_for_the_face_check_and_the_review(env, api):
    api.default = not_found("passport")
    await to_passport(env, send_photo=False)
    await env.identity_image(data=make_image())
    (row,) = [d for d in await docs(env) if d.kind == "ID_FRONT"]
    assert row.status == "ACCEPTED" and await env.c.identity.storage.get(row.storage_key)


async def test_a_leftover_rejected_row_of_the_same_photo_does_not_block_a_resend(env, api):
    """Rows rejected before unreadable IDs were deleted still hold their hash: the farmer's own one is cleared."""
    photo = make_image()
    api.name("John Kamau")
    await to_passport(env, send_photo=False)
    farmer = await env.farmer()
    async with env.c.db.sessionmaker() as s, s.begin():
        s.add(IdentityDocument(
            farmer_id=farmer.id, country="BW", kind="ID_FRONT", id_document_type="PASSPORT", wa_media_id="OLDMEDIA",
            storage_key="identity/old/id_front/old.jpg", mime_type="image/jpeg", size_bytes=len(photo),
            sha256=hashlib.sha256(photo).hexdigest(), quality_result={}, attempt=1, status="REJECTED",
            name_check_status="NOT_FOUND"))
    await env.identity_image(data=photo)
    assert "already been used" not in " ".join(env.graph.texts())
    (row,) = [d for d in await docs(env) if d.kind == "ID_FRONT"]
    assert row.status == "ACCEPTED" and row.wa_media_id != "OLDMEDIA" and await env.step() == "COLLECT_SELFIE"


async def test_a_photo_from_another_farmer_or_an_accepted_one_is_still_refused_as_reused(env, api):
    photo = make_image()
    api.name("John Kamau")
    await to_passport(env, send_photo=False)
    await env.identity_image(data=photo)  # accepted
    assert await env.step() == "COLLECT_SELFIE"
    await env.identity_image(data=photo)  # the same bytes as the accepted ID, now as the selfie
    assert "already been used" in env.graph.texts()[-1]


async def test_a_name_match_is_not_announced_to_the_farmer(env, api):
    api.name("John Kamau")
    await to_passport(env)
    receipt = env.graph.texts()[-1].split("\n\n")[0]
    assert receipt == "Thank you, your ID has been received ✅."  # the plain receipt, nothing about the name or a review


def _old_id_row(farmer_id, photo: bytes, status: str, media: str = "OLDMEDIA") -> IdentityDocument:
    return IdentityDocument(
        farmer_id=farmer_id, country="BW", kind="ID_FRONT", id_document_type="PASSPORT", wa_media_id=media,
        storage_key="identity/old/id_front/old.jpg", mime_type="image/jpeg", size_bytes=len(photo),
        sha256=hashlib.sha256(photo).hexdigest(), quality_result={}, attempt=1, status=status)


async def test_an_id_photo_the_farmer_replaced_can_be_used_again(env, api):
    photo = make_image()
    api.name("John Kamau")
    await to_passport(env, send_photo=False)
    farmer = await env.farmer()
    async with env.c.db.sessionmaker() as s, s.begin():
        s.add(_old_id_row(farmer.id, photo, "SUPERSEDED"))  # e.g. replaced after [Upload another ID]
    await env.identity_image(data=photo)
    assert "already been used" not in " ".join(env.graph.texts())
    rows = [d for d in await docs(env) if d.kind == "ID_FRONT"]
    assert [d.status for d in rows] == ["ACCEPTED"] and rows[0].wa_media_id != "OLDMEDIA"  # the old row is gone
    assert await env.step() == "COLLECT_SELFIE"


async def test_another_farmers_id_photo_is_still_refused(env, api):
    photo = make_image()
    api.name("John Kamau")
    await to_passport(env, send_photo=False)
    async with env.c.db.sessionmaker() as s, s.begin():
        s.add(_old_id_row(uuid.uuid4(), photo, "SUPERSEDED", "OTHERMEDIA"))  # another farmer's
    await env.identity_image(data=photo)
    assert "already been used" in env.graph.texts()[-1] and await env.step() == "COLLECT_ID_DOCUMENT"
