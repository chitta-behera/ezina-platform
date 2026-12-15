"""The ID step for every country: the message names the farmer's own ID (countries.yaml), and the name check works on
any card layout (Layer 1: the farmer's name tokens over all the OCR text; Layer 2: the printed name field).

AWS is never called: the OCR is a fake, or Rekognition / S3 clients are stubbed (the integration test at the end).
The ZM fixture is written for these tests (no real NRC was available): its labels are starting values to confirm on
sample cards. The KE, BW and IN fixtures are the ezina_id_verify package's own DetectText samples.
"""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path

import pytest
from ezina_id_verify import rekognition
from ezina_id_verify.name.ocr import OcrLine, lines_from_response

from app.config import Settings
from app.enums import NameCheckStatus
from app.models import IdentityDocument
from app.schemas.conversation import Draft
from app.services import identity_service, name_match
from app.services.conversation_service import stamp_country
from app.services.doc_extract_service import DocExtractService
from app.services.identity_service import IdentityService
from app.workflows import identity_flow
from app.workflows import messages as M
from ezina_domain.storage import S3Storage
from tests.conftest import make_image

FIXTURES = Path(__file__).resolve().parents[2] / "ezina_id_verify" / "tests" / "fixtures"
IMAGE = make_image((1000, 640))


def fixture_lines(name: str) -> list[OcrLine]:
    return lines_from_response(json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8")))


def make_lines(*texts: str) -> list[OcrLine]:
    return [OcrLine(text=t, confidence=98.0, top=0.08 + i * 0.08, left=0.1, height=0.05) for i, t in enumerate(texts)]


ZM_NRC = make_lines(  # the green NRC, as DetectText would read it (front)
    "REPUBLIC OF ZAMBIA", "NATIONAL REGISTRATION CARD", "NRC No. 123456/78/1", "NAME", "MWILA CHANDA BANDA",
    "DATE OF BIRTH 12/05/1984", "SEX M", "VILLAGE KANAKANTAPA", "CHIEF NKOMESHA", "DISTRICT CHONGWE",
)


class Ocr:
    def __init__(self, lines: list[OcrLine]):
        self.lines, self.calls = lines, 0

    async def read_lines(self, image: bytes) -> list[OcrLine]:
        self.calls += 1
        return self.lines


def service(lines: list[OcrLine]) -> DocExtractService:
    return DocExtractService(Settings(_env_file=None, doc_extract_enabled=True), ocr=Ocr(lines))


class Storage:
    def __init__(self, data: bytes = IMAGE):
        self.data = data

    async def get(self, key: str) -> bytes:
        return self.data


async def check(country: str, code: str, lines: list[OcrLine], given: str) -> IdentityDocument:
    """Layer 1 + Layer 2 on these OCR lines, as the identity step runs them; the row keeps the result."""
    ids = IdentityService(Settings(_env_file=None), whatsapp=None, storage=Storage())
    doc = IdentityDocument(country=country, id_document_type=code, storage_key="k")
    assert await ids.extract_name(doc, service(lines)) == NameCheckStatus.PENDING
    ids.compare_name(doc, given)
    return doc


# ------------------------------------------------------------------ the ID message, per country
CHOOSE = "Now, to verify you, which ID will you send? It is kept private and used only for verification."


@pytest.mark.parametrize("wa_id,country,ids", [
    ("260971234567", "ZM", ["ZAMBIA_NRC", "PASSPORT", "DRIVING_LICENCE"]),
    ("26771234567", "BW", ["OMANG", "PASSPORT", "DRIVING_LICENCE"]),
    ("919876543210", "IN", ["AADHAAR_MASKED", "VOTER_ID", "PAN", "KCC", "DRIVING_LICENCE"]),
])
def test_a_country_with_several_ids_asks_which_one_first(wa_id, country, ids):
    d = Draft()
    stamp_country(d, wa_id)
    identity_flow.ensure_single_type(d)  # nothing is chosen for the farmer
    reply = M.id_prompt(d)
    assert d.id_country == country and d.id_type is None
    assert reply.body == CHOOSE and reply.list_button_label == "Choose ID"
    assert [r.id for r in reply.list_rows] == [f"idtype_{c}" for c in ids] + ["idtype_none", "nav_skip"]


@pytest.mark.parametrize("wa_id,code,name,mask", [
    ("260971234567", "ZAMBIA_NRC", "National Registration Card (NRC)", False),
    ("260971234567", "PASSPORT", "Passport", False),
    ("26771234567", "OMANG", "National Identity Card (Omang)", False),
    ("919876543210", "AADHAAR_MASKED", "Aadhaar card", True),
    ("919876543210", "PAN", "PAN card", False),
])
def test_the_photo_request_names_only_the_chosen_id_and_its_own_tips(wa_id, code, name, mask):
    d = Draft()
    stamp_country(d, wa_id)
    identity_flow.select_type(d, identity_flow.find_type(d.id_country, code))
    reply = M.id_prompt(d)
    assert reply.body.startswith(f"Now, to verify you, please send a clear photo of the *front* of your {name}.\n")
    assert ("cover the first 8 digits" in reply.body) == mask
    assert "also send" not in reply.body and [b.id for b in reply.buttons] == [M.BTN_SKIP]


def test_kenya_has_one_id_so_the_photo_is_asked_for_directly():
    d = Draft()
    stamp_country(d, "254712345678")
    identity_flow.ensure_single_type(d)
    reply = M.id_prompt(d)
    assert d.id_type == "KENYA_ID" and [b.id for b in reply.buttons] == [M.BTN_SKIP]
    assert "front* of your National ID card (including the Maisha card)." in reply.body
    assert "cover the first 8 digits" not in reply.body


def test_an_unknown_country_gets_the_generic_message_and_a_warning(caplog):
    identity_flow._warned.discard("US")
    d = Draft()
    with caplog.at_level(logging.WARNING, logger="ezina.identity"):
        stamp_country(d, "15551234567")
        identity_flow.ensure_single_type(d)
        body = M.id_prompt(d).body
    assert ("front* of your government-issued photo ID, such as your national ID card or passport." in body)
    assert "no ID documents configured" in caplog.text and caplog.records[-1].country == "US"


def test_a_typed_id_name_is_recognised():
    assert identity_flow.match_type_text("ZM", "nrc").code == "ZAMBIA_NRC"
    assert identity_flow.match_type_text("BW", "omang").code == "OMANG"
    assert identity_flow.match_type_text("ZM", "driving license").code == "DRIVING_LICENCE"
    assert identity_flow.match_type_text("IN", "aadhaar").code == "AADHAAR_MASKED"


def test_a_draft_saved_with_the_kenyan_id_for_another_country_is_corrected():
    d = Draft(country="KE", id_country="KE", id_type="KENYA_ID")  # an Indian number, saved before the fix
    stamp_country(d, "919876543210")
    identity_flow.ensure_single_type(d)
    assert (d.id_country, d.id_type) == ("IN", None)  # the farmer is asked which Indian ID
    kept = Draft(country="KE", id_country="KE", id_type="KENYA_ID", id_front_doc="x")  # a photo already accepted
    stamp_country(kept, "919876543210")
    assert (kept.id_country, kept.id_type) == ("KE", "KENYA_ID")


def test_no_identity_text_hard_codes_a_country_or_an_id():
    texts = [v for v in vars(M).values() if isinstance(v, str)] + list(M.ID_TEXTS["en"].values())
    for t in texts:
        assert not re.search(r"\b(Kenyan?|Zambian?|Botswanan?|Indian?|Aadhaar|Omang|NRC|Maisha)\b", t), t
    source = (Path(identity_flow.__file__).read_text() + Path(M.__file__).read_text())
    assert "Kenyan" not in source


async def test_the_flow_asks_an_indian_farmer_which_id_then_for_that_photo(env):
    wa = "919876543210"
    await env.register_until("address", wa_id=wa, choose_id=False)
    assert env.graph.texts()[-1] == CHOOSE
    await env.identity_image(wa_id=wa, choose=False)  # a photo before choosing: asked to choose first
    assert env.graph.texts()[-1].startswith("First, please choose which ID you want to send.")
    await env.list_reply("idtype_AADHAAR_MASKED", "Aadhaar", wa_id=wa)
    body = env.graph.texts()[-1]
    assert "front* of your Aadhaar card." in body and "cover the first 8 digits" in body
    assert (await env.answers("+" + wa))["id_type"] == "AADHAAR_MASKED"
    await env.text("pan card", wa_id=wa)  # a typed ID name before the photo switches to it
    assert "front* of your PAN card." in env.graph.texts()[-1] and "8 digits" not in env.graph.texts()[-1]


# ------------------------------------------------------------------ Layer 1: tokens over all the OCR text
def W(*texts: str) -> list[str]:
    return [w for t in texts for w in name_match.words(t)]


@pytest.mark.parametrize("given,ocr,status,score", [
    ("Mary Wanjiru Kamau", ["KAMAU WANJIRU MARY"], NameCheckStatus.MATCHED, 100.0),  # any order
    ("Mary Wanjiru Kamau", ["KAMAU WANJLRU MARY"], NameCheckStatus.MATCHED, 100.0),  # one OCR error
    ("Mary Wanjiru Kamau", ["REPUBLIC OF KENYA", "MARY OTIENO"], NameCheckStatus.PARTIAL, 33.33),  # 1 of 3
    ("Mary Wanjiru Kamau", ["REPUBLIC OF KENYA", "JOHN OTIENO"], NameCheckStatus.MISMATCH, 0.0),
    ("Mary Wanjiru Kamau", [], NameCheckStatus.ERROR, 0.0),  # the OCR failed
    ("Mary Wanjiru Kamau", ["KAMAU MARY", "DATE OF BIRTH"], NameCheckStatus.MATCHED, 66.67),  # 2 of 3 is enough
    ("John Banda", ["BANDA PETER"], NameCheckStatus.PARTIAL, 50.0),  # 1 of 2 is not
    ("Mr. J. Banda", ["BANDA JOSEPH"], NameCheckStatus.MATCHED, 100.0),  # titles and initials are ignored
    ("Zoë Müller-Phiri", ["ZOE MULLER PHIRI"], NameCheckStatus.MATCHED, 100.0),  # accents and punctuation
])
def test_token_match(given, ocr, status, score):
    out = name_match.token_match(given, W(*ocr))
    assert (out.status, out.score) == (status, score)


def test_short_tokens_need_an_exact_match():
    assert name_match.token_match("Ali Moyo", W("ALL MOYD")).status == NameCheckStatus.MISMATCH
    assert name_match.token_match("Wanjiru", W("WANJRU")).status == NameCheckStatus.MATCHED  # 7 letters, 1 edit
    assert name_match.token_match("Wanjiru", W("WANLRX")).status == NameCheckStatus.MISMATCH  # 2 edits


def test_names_are_masked_in_logs():
    assert name_match.mask_name("Mary Kamau") == "M*** K****" and name_match.mask_name(None) == "-"


# ------------------------------------------------------------------ one card per country, both layers
@pytest.mark.parametrize("country,code,lines,given,printed", [
    ("ZM", "ZAMBIA_NRC", ZM_NRC, "Chanda Mwila Banda", "MWILA CHANDA BANDA"),
    ("KE", "KENYA_ID", fixture_lines("kenya_old"), "Muthoni Wanjiku Kamau", "WANJIKU MUTHONI KAMAU"),
    ("KE", "KENYA_ID", fixture_lines("kenya_new"), "Wanjiku Kamau", "WANJIKU MUTHONI KAMAU"),  # Maisha layout
    ("BW", "OMANG", fixture_lines("omang"), "Keabetswe Motswana", "KEABETSWE THATO MOTSWANA"),
    ("IN", "AADHAAR_MASKED", fixture_lines("aadhaar_front"), "Asha Patel", "ASHA DEVI PATEL"),
])
async def test_each_countrys_card_matches_and_its_printed_name_is_read(country, code, lines, given, printed):
    doc = await check(country, code, lines, given)
    assert doc.name_check_status == "MATCHED" and doc.extracted_name == printed
    assert doc.name_match_detail["all_text_status"] == "MATCHED"
    assert doc.name_match_detail["printed_name_status"] in ("MATCHED", "PARTIAL")
    assert not any(ch.isdigit() for ch in json.dumps(doc.name_match_detail["tokens_matched"]))


async def test_the_indian_aadhaar_example_still_matches():
    """Regression: the Aadhaar sample that worked before the Kenyan fallback broke it."""
    doc = await check("IN", "AADHAAR_MASKED", fixture_lines("aadhaar_front"), "Asha Devi Patel")
    assert doc.name_check_status == "MATCHED" and float(doc.name_match_score) == 100.0
    assert doc.extracted_name == "ASHA DEVI PATEL" and doc.name_extract_method == "layout"
    assert doc.name_match_detail["tokens_matched"] == ["ASHA", "DEVI", "PATEL"]


async def test_a_card_whose_label_is_not_found_still_gets_the_all_text_check():
    lines = make_lines("REPUBLIC OF ZAMBIA", "NATIONAL REGISTRATION CARD", "MWILA CHANDA BANDA", "12/05/1984")
    doc = await check("ZM", "ZAMBIA_NRC", lines, "Mwila Banda")
    assert doc.name_check_status == "MATCHED" and doc.name_match_detail["decided_by"] == "all_text"


async def test_a_different_persons_card_is_a_mismatch_and_another_order_is_fine():
    doc = await check("BW", "OMANG", fixture_lines("omang"), "Kabo Sechele")
    assert doc.name_check_status == "MISMATCH" and doc.name_match_detail["tokens_matched"] == []
    doc = await check("KE", "KENYA_ID", fixture_lines("kenya_old"), "Kamau Muthoni")
    assert doc.name_check_status == "MATCHED"


async def test_an_unreadable_photo_is_an_error_not_a_mismatch():
    ids = IdentityService(Settings(_env_file=None), whatsapp=None, storage=Storage())
    doc = IdentityDocument(country="ZM", id_document_type="ZAMBIA_NRC", storage_key="k")
    assert await ids.extract_name(doc, service(make_lines("ZM"))) == NameCheckStatus.ERROR
    assert doc.name_check_status == "ERROR" and doc.name_match_detail["reason"] == "ocr_too_little_text"


async def test_one_log_line_per_upload_with_counts_and_a_masked_name_only(caplog):
    with caplog.at_level(logging.INFO, logger="ezina.identity"):
        await check("ZM", "ZAMBIA_NRC", ZM_NRC, "Mwila Chanda Banda")
    (rec,) = [r for r in caplog.records if r.getMessage() == "id name check"]
    assert (rec.country, rec.doc_type, rec.status, rec.score, rec.ocr_lines) == ("ZM", "ZAMBIA_NRC", "MATCHED", 100.0, 10)
    assert rec.image_size == "1000x640" and rec.image_bytes == len(IMAGE) and rec.name_candidate == "M**** C***** B****"
    assert (rec.tokens_found, rec.tokens_total, rec.error) == (3, 3, None)
    logged = " ".join(f"{r.getMessage()} {r.__dict__}" for r in caplog.records)
    assert "MWILA" not in logged and "123456" not in logged and "KANAKANTAPA" not in logged


# ------------------------------------------------------------------ the identity step end to end (AWS stubbed)
def detect_text(*texts: str) -> dict:
    return {"TextDetections": [
        {"DetectedText": t, "Type": "LINE", "Id": i, "Confidence": 98.0,
         "Geometry": {"BoundingBox": {"Width": 0.5, "Height": 0.05, "Left": 0.1, "Top": 0.08 + i * 0.08}}}
        for i, t in enumerate(texts)]}


class Rekognition:
    """boto3's Rekognition client, stubbed: DetectText answers the card; the image must arrive in full."""

    def __init__(self, response: dict):
        self.response, self.images = response, []

    def detect_text(self, **kw):
        self.images.append(kw["Image"]["Bytes"])
        return self.response


class S3:
    def __init__(self):
        self.objects: dict[tuple[str, str], bytes] = {}

    def put_object(self, Bucket, Key, Body, **kw):
        self.objects[(Bucket, Key)] = Body

    def get_object(self, Bucket, Key):
        import io
        return {"Body": io.BytesIO(self.objects[(Bucket, Key)])}

    def delete_object(self, Bucket, Key):
        self.objects.pop((Bucket, Key), None)


@pytest.fixture
def aws(env, monkeypatch):
    rk = Rekognition(detect_text("REPUBLIC OF ZAMBIA", "NATIONAL REGISTRATION CARD", "NAME", "JOHN KAMAU",
                                 "DATE OF BIRTH 12/05/1984", "DISTRICT CHONGWE"))
    rekognition.set_client(rk)
    s3 = S3()
    storage = S3Storage.__new__(S3Storage)
    storage.client, storage.bucket, storage.encrypt = s3, "identity", True
    monkeypatch.setattr(env.c.identity, "storage", storage)
    env.c.settings.doc_extract_enabled = True
    env.c.doc_extract = DocExtractService(env.c.settings)  # the real Rekognition OCR path
    yield rk, s3
    rekognition.set_client(None)


async def test_upload_ocr_match_saved_and_the_flow_continues(env, aws, caplog):
    rk, s3 = aws
    zm = "260971234567"
    await env.register_until("address", wa_id=zm)
    with caplog.at_level(logging.INFO, logger="ezina.identity"):
        await env.identity_image(wa_id=zm)
    (row,) = [d for d in await env.all(IdentityDocument) if d.kind == "ID_FRONT"]
    stored = s3.objects[("identity", row.storage_key)]
    assert rk.images and len(rk.images) == 1  # one DetectText call, on the image read back from S3 in full
    assert row.country == "ZM" and row.id_document_type == "ZAMBIA_NRC"
    assert row.name_check_status == "MATCHED" and row.extracted_name == "JOHN KAMAU"
    assert row.name_extract_method == "config_label" and row.name_match_detail["tokens_matched"] == ["JOHN", "KAMAU"]
    assert len(stored) > 0 and await env.step("+260971234567") == "COLLECT_SELFIE"
    assert M.ID_RECEIVED in env.graph.texts()[-1] and "JOHN KAMAU" not in " ".join(env.graph.texts())
    assert [r for r in caplog.records if r.getMessage() == "id name check"][0].status == "MATCHED"


async def test_a_rekognition_failure_is_recorded_and_the_flow_continues(env, aws):
    rk, _ = aws

    def denied(**kw):
        from botocore.exceptions import ClientError
        raise ClientError({"Error": {"Code": "AccessDeniedException", "Message": "no"}}, "DetectText")

    rk.detect_text = denied
    await env.register_until("address", wa_id="260971234567")
    await env.identity_image(wa_id="260971234567")
    (row,) = [d for d in await env.all(IdentityDocument) if d.kind == "ID_FRONT"]
    assert row.name_check_status == "ERROR" and row.name_match_detail["reason"] == "AccessDeniedException"
    assert await env.step("+260971234567") == "COLLECT_SELFIE" and M.NAME_NOT_READ in env.graph.texts()[-1]


def test_identity_service_module_has_no_country_names():
    assert "Kenya" not in Path(identity_service.__file__).read_text()


# ------------------------------------------------------------------ the face check, the same for every country
@pytest.mark.parametrize("wa_id", ["260971234567", "254712345678", "26771234567", "919876543210"])
async def test_the_face_check_gets_the_stored_id_and_selfie_bytes_in_every_country(env, aws, monkeypatch, wa_id):
    from app.services import face_verify_service
    from app.services.face_verify_service import FaceVerifyService
    from tests.test_face_check import FaceMock

    rk, s3 = aws
    face = FaceMock()
    face.verdict(verified=True, similarity=97.0, confidence_band="match")
    monkeypatch.setattr(face_verify_service, "match_face", face)
    env.c.settings.face_verify_enabled = True
    env.c.face_verify = FaceVerifyService(env.c.settings)
    await env.register_until("selfie", wa_id=wa_id)
    rows = {d.kind: d for d in await env.all(IdentityDocument)}
    stored_id = s3.objects[("identity", rows["ID_FRONT"].storage_key)]
    stored_selfie = s3.objects[("identity", rows["SELFIE"].storage_key)]
    assert face.requests == [(stored_id, stored_selfie)]  # the ID front's and the selfie's own bytes, from S3
    assert rows["SELFIE"].face_check_status == "MATCHED" and await env.step("+" + wa_id) == "REVIEW"


async def test_a_face_check_failure_is_recorded_as_error_and_the_flow_continues(env, aws, monkeypatch):
    from ezina_id_verify import RekognitionServiceError

    from app.services import face_verify_service
    from app.services.face_verify_service import FaceVerifyService
    from tests.test_face_check import FaceMock

    face = FaceMock()
    face.script = [RekognitionServiceError("denied", "AccessDeniedException")]
    monkeypatch.setattr(face_verify_service, "match_face", face)
    env.c.settings.face_verify_enabled = True
    env.c.face_verify = FaceVerifyService(env.c.settings)
    await env.register_until("selfie", wa_id="260971234567")
    (selfie,) = [d for d in await env.all(IdentityDocument) if d.kind == "SELFIE"]
    assert selfie.face_check_status == "ERROR" and await env.step("+260971234567") == "REVIEW"
