"""Shared test harness: sqlite DB, mocked Meta Graph API (httpx.MockTransport), scripted fake Claude."""
from __future__ import annotations

import hashlib
import hmac
import io
import itertools
import json
import os
import time
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
from PIL import Image
from sqlalchemy import select

from app.config import Settings
from app.database import Base, Database
from app.enums import Intent
from app.main import create_app
from app.models import ConversationSession, CropRegistration, Farmer
from app.schemas.ai_response import AIResponse
from app.services import crop_service
from app.services.claude_service import ClaudeService
from app.services.container import Container
from app.services.media_service import MediaService
from app.services.ops_notifier import OpsNotifier
from app.services.rate_limiter import RateLimiter
from app.services.storage_service import LocalStorage
from app.services.whatsapp_service import WhatsAppService

FIXTURES = Path(__file__).parent / "fixtures"
APP_SECRET = "test-app-secret"
VERIFY_TOKEN = "test-verify-token"
ADMIN_KEY = "test-admin-key"
WA_ID = "26771234567"
E164 = "+26771234567"
JPEG = b"\xff\xd8\xff\xe0" + b"x" * 200


def make_image(size=(800, 800), fmt="JPEG") -> bytes:
    """A real, decodable image that is unique on every call (identity images are checked for reuse by hash)."""
    small = Image.frombytes("RGB", (16, 16), os.urandom(16 * 16 * 3))
    buf = io.BytesIO()
    small.resize(size).save(buf, format=fmt)
    return buf.getvalue()


PDF = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF"


def make_ai(intent=Intent.GENERAL_QUESTION, *, text="", conf=0.95, lang="en") -> AIResponse:
    return AIResponse(intent=intent, confidence=conf, suggested_response=text, language=lang)


class FakeClaude(ClaudeService):
    """Returns scripted AIResponses in order (no network). Records the contexts it was given.

    Claude is only asked about free text at the main menu, so most tests never script it: an unscripted call fails.
    """

    def __init__(self, settings):
        super().__init__(settings)
        self.script: list[AIResponse | None] = []
        self.contexts = []

    def push(self, *responses):
        self.script.extend(responses)

    async def interpret(self, ctx):
        self.contexts.append(ctx)
        if not self.script:
            raise AssertionError(f"unscripted Claude call: {ctx.message_text!r}")
        return self.script.pop(0)


class GraphMock:
    """Mock of the Meta Graph API. Records every request; failures can be injected."""

    def __init__(self):
        self.sent: list[dict] = []
        self.requests: list[httpx.Request] = []
        self.fail_with: list[httpx.Response] = []  # popped first, one per request
        self.media: dict[str, tuple[str, bytes]] = {"MEDIA1": ("image/jpeg", JPEG)}
        self._ids = itertools.count(1)

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.fail_with:
            return self.fail_with.pop(0)
        path = request.url.path
        if request.method == "POST" and path.endswith("/messages"):
            body = json.loads(request.content)
            if body.get("status") == "read":
                return httpx.Response(200, json={"success": True})
            self.sent.append(body)
            return httpx.Response(200, json={"messages": [{"id": f"wamid.OUT{next(self._ids)}"}]})
        if request.method == "GET" and "lookaside" in request.url.host:
            return httpx.Response(200, content=self.media[request.url.path.strip("/")][1])
        if request.method == "GET":
            media_id = path.strip("/").split("/")[-1]
            if media_id in self.media:
                mime, data = self.media[media_id]
                return httpx.Response(
                    200, json={"id": media_id, "mime_type": mime, "file_size": len(data),
                               "url": f"https://lookaside.fbsbx.com/{media_id}"},
                )
        return httpx.Response(404, json={"error": {"message": "not found", "code": 100}})

    # --- convenience
    def texts(self) -> list[str]:
        out = []
        for b in self.sent:
            if b["type"] == "text":
                out.append(b["text"]["body"])
            elif b["type"] == "interactive":
                out.append(b["interactive"]["body"]["text"])
            else:
                out.append(f"[{b['type']}]")
        return out

    def last(self) -> dict:
        return self.sent[-1]

    def last_buttons(self) -> list[str]:
        a = self.last()["interactive"]["action"]
        return [b["reply"]["id"] for b in a["buttons"]] if "buttons" in a else [r["id"] for r in a["sections"][0]["rows"]]


class Env:
    def __init__(self, app, container, graph, claude, client):
        self.app, self.c, self.graph, self.claude, self.client = app, container, graph, claude, client
        self._n = itertools.count(1)
        self._ts = int(time.time())

    # ---- webhook helpers
    @staticmethod
    def sign(body: bytes, secret: str = APP_SECRET) -> str:
        return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()

    def fixture(self, name: str, wa_id: str = WA_ID, msg_id: str | None = None, ts: int | None = None, **extra) -> dict:
        raw = (FIXTURES / f"{name}.json").read_text()
        raw = (raw.replace("__WA_ID__", wa_id).replace("__MSG_ID__", msg_id or f"wamid.IN{next(self._n)}")
               .replace("__TS__", str(ts or self._ts)).replace("__WAMID__", extra.get("wamid", "")))
        self._ts += 1
        return json.loads(raw)

    async def post(self, payload: dict, *, secret: str = APP_SECRET, signed: bool = True):
        body = json.dumps(payload).encode()
        headers = {"Content-Type": "application/json"}
        if signed:
            headers["X-Hub-Signature-256"] = self.sign(body, secret)
        r = await self.c_post(body, headers)
        await self.app.state.processor.drain()
        return r

    async def c_post(self, body, headers):
        return await self.client.post("/webhook", content=body, headers=headers)

    @staticmethod
    def _msg(p: dict) -> dict:
        return p["entry"][0]["changes"][0]["value"]["messages"][0]

    async def text(self, body: str, wa_id: str = WA_ID, **kw):
        p = self.fixture("text", wa_id, **kw)
        self._msg(p)["text"]["body"] = body
        return await self.post(p)

    async def button(self, bid: str, title: str = "x", wa_id: str = WA_ID):
        p = self.fixture("interactive_button", wa_id)
        self._msg(p)["interactive"]["button_reply"] = {"id": bid, "title": title}
        return await self.post(p)

    async def list_reply(self, rid: str, title: str = "x", wa_id: str = WA_ID):
        p = self.fixture("interactive_list", wa_id)
        self._msg(p)["interactive"]["list_reply"] = {"id": rid, "title": title}
        return await self.post(p)

    async def quick_reply(self, payload: str, text: str = "x", wa_id: str = WA_ID):
        """A template quick-reply button (type "button", the payload set when the template was sent)."""
        p = self.fixture("text", wa_id)
        m = self._msg(p)
        del m["text"]
        m["type"], m["button"] = "button", {"payload": payload, "text": text}
        return await self.post(p)

    async def location(self, wa_id: str = WA_ID, lat=-1.2921, lon=36.8219, name: str | None = "My farm",
                       address: str | None = "Gaborone"):
        p = self.fixture("location", wa_id)
        loc = self._msg(p)["location"]
        loc.update(latitude=lat, longitude=lon, name=name, address=address)
        for k in ("name", "address"):
            if loc[k] is None:
                del loc[k]  # a pin of the current location: WhatsApp sends coordinates only
        return await self.post(p)

    async def image(self, wa_id: str = WA_ID, media_id: str = "MEDIA1", ts: int | None = None):
        p = self.fixture("image", wa_id, ts=ts)
        self._msg(p)["image"]["id"] = media_id
        return await self.post(p)

    # ---- identity (ID document / selfie) helpers
    def add_media(self, *, size=(800, 800), fmt="JPEG", mime="image/jpeg", data: bytes | None = None) -> str:
        mid = f"IDMEDIA{next(self._n)}"
        self.graph.media[mid] = (mime, data if data is not None else make_image(size, fmt))
        return mid

    async def identity_image(self, wa_id: str = WA_ID, ts: int | None = None, *, choose: bool = True, **kw):
        """Send a fresh, valid image (as a WhatsApp image message) unless kw says otherwise. If "which ID?" is the
        open question (several IDs: at the start, after Upload another ID, after editing the ID), the main ID is
        chosen first, unless choose=False."""
        from app.workflows import messages as M

        texts = self.graph.texts()
        if choose and texts and texts[-1].endswith(M.id_text("id.choose")):
            await self.choose_main_id(wa_id)
        return await self.image(wa_id, self.add_media(**kw), ts=ts)

    async def document(self, wa_id: str = WA_ID, *, media_id: str | None = None, mime: str = "application/pdf",
                       data: bytes | None = None):
        if data is None and mime == "application/pdf":
            data = PDF
        fmt = {"image/png": "PNG", "image/webp": "WEBP"}.get(mime, "JPEG")
        mid = media_id or self.add_media(mime=mime, data=data, fmt=fmt)
        p = self.fixture("document", wa_id)
        self._msg(p)["document"].update(id=mid, mime_type=mime)
        return await self.post(p)

    # ---- db helpers
    async def db(self, fn):
        async with self.c.db.sessionmaker() as s:
            return await fn(s)

    async def farmer(self, wa_id: str = E164) -> Farmer | None:
        return await self._one(Farmer, Farmer.wa_id == wa_id)

    async def _one(self, model, *where):
        async with self.c.db.sessionmaker() as s:
            return (await s.execute(select(model).where(*where))).scalars().first()

    async def all(self, model, *where):
        async with self.c.db.sessionmaker() as s:
            return (await s.execute(select(model).where(*where))).scalars().all()

    async def sess(self, wa_id: str = E164) -> ConversationSession | None:
        return await self._one(ConversationSession, ConversationSession.phone == wa_id)

    async def step(self, wa_id: str = E164) -> str | None:
        return (await self.sess(wa_id)).current_step

    async def answers(self, wa_id: str = E164) -> dict:
        return (await self.sess(wa_id)).answers

    async def crops(self, wa_id: str = E164) -> list[CropRegistration]:
        f = await self.farmer(wa_id)
        return list(await self.all(CropRegistration, CropRegistration.farmer_id == f.id))

    async def decide(self, entity: str, entity_id, action: str, note: str | None = None,
                     fields: list[str] | None = None, ops_user: str = "ops-user-1", notify: bool = True):
        """An Ops decision as ezina-core records it (the review API lives there now): the status change, a
        review_actions row and a pending review_notifications row in one transaction; then, with `notify`, one
        pass of ezina-connect's notifier sends the WhatsApp message."""
        from app.database import utcnow
        from app.models import ReviewActionLog, ReviewNotification
        from app.services.review_notifier import ReviewNotifier
        status = {"approve": "approved", "reject": "rejected", "request_info": "needs_info"}[action]
        model = Farmer if entity == "farmer" else CropRegistration
        async with self.c.db.sessionmaker() as s, s.begin():
            row = await s.get(model, entity_id)
            assert row.status == "pending_review", row.status
            row.status, row.review_note, row.review_requested_fields = status, note, fields
            row.reviewed_by, row.reviewed_at = ops_user, utcnow()
            act = ReviewActionLog(entity_type=entity, entity_id=entity_id, action=action, note=note,
                                  requested_fields=fields, ops_user_id=ops_user)
            s.add(act)
            await s.flush()
            s.add(ReviewNotification(review_action_id=act.id, entity_type=entity, entity_id=entity_id, action=action,
                                     note=note, requested_fields=fields, status="pending", attempts=0,
                                     next_attempt_at=utcnow()))
        if notify:
            await ReviewNotifier(self.c).process_due()

    async def notifications(self):
        from app.models import ReviewNotification
        return list(await self.all(ReviewNotification))

    # ---- farmer registration (individual farmer, KE)
    FARMER_STEPS = ["start", "consent", "name", "type", "address", "id", "selfie", "submit"]
    ADDRESS = "Kiamba Village, Njoro, Nakuru"

    async def choose_main_id(self, wa_id: str = WA_ID) -> None:
        """A country with several IDs is asked "which ID?" first: choose its main one (the first in countries.yaml)."""
        from app.workflows import identity_flow
        from ezina_domain.phone_country import country_from_phone

        types = identity_flow.id_types(country_from_phone(wa_id))
        if len(types) > 1:
            await self.list_reply(f"idtype_{types[0].code}", types[0].short, wa_id=wa_id)

    async def register_until(self, point: str, *, skip_identity: bool = False, wa_id: str = WA_ID,
                             choose_id: bool = True) -> None:
        """Drive farmer registration (an individual farmer) through `point` (inclusive). After the address, a country
        with several IDs shows "which ID?": the main one is chosen unless choose_id=False (or the ID is skipped)."""
        for s in self.FARMER_STEPS[: self.FARMER_STEPS.index(point) + 1]:
            if s == "start":
                await self.text("Hi", wa_id=wa_id)
            elif s == "consent":
                await self.button("consent_yes", "Yes", wa_id=wa_id)
            elif s == "name":
                await self.text("John Kamau", wa_id=wa_id)
            elif s == "type":
                await self.list_reply("opt_individual", "Individual farmer", wa_id=wa_id)
            elif s == "address":
                await self.text(self.ADDRESS, wa_id=wa_id)
                if choose_id and not skip_identity:
                    await self.choose_main_id(wa_id)
            elif s in ("id", "selfie"):
                if skip_identity:
                    await self.button("nav_skip", "Skip", wa_id=wa_id)
                else:
                    await self.identity_image(wa_id=wa_id)
            elif s == "submit":
                await self.button("review_submit", "Submit", wa_id=wa_id)

    async def approved_farmer(self, wa_id: str = WA_ID) -> Farmer:
        await self.register_until("submit", skip_identity=True, wa_id=wa_id)
        f = await self.farmer(to_e164_test(wa_id))
        await self.decide("farmer", f.id, "approve", ops_user="ops@test")
        return await self.farmer(to_e164_test(wa_id))

    # ---- crop registration (maize, 2 acres, 20 bags of 90 kg, 10 bags for sale)
    CROP_STEPS = ["start", "crop", "location", "area", "unit", "variety", "planting", "harvest", "qty", "qty_unit",
                  "kg_per_bag", "sale", "photo1", "photo2"]

    async def crop_until(self, point: str, *, planting: str = "", harvest: str = "") -> None:
        from datetime import date
        from app.workflows.validators import add_months, month_start
        today = month_start(date.today())
        planting = planting or add_months(today, -1).strftime("%Y-%m")
        harvest = harvest or add_months(today, 3).strftime("%Y-%m")
        for s in self.CROP_STEPS[: self.CROP_STEPS.index(point) + 1]:
            if s == "start":
                await self.button("menu_register_crop", "Register a crop")
            elif s == "crop":
                await self.text("Maize")
            elif s == "location":
                await self.location()
            elif s == "area":
                await self.text("2")
            elif s == "unit":
                await self.button("opt_acre", "Acres")
            elif s == "variety":
                await self.text("H614")
            elif s == "planting":
                await self.list_reply(f"month_{planting}", planting)
            elif s == "harvest":
                await self.list_reply(f"month_{harvest}", harvest)
            elif s == "qty":
                await self.text("20")
            elif s == "qty_unit":
                await self.button("opt_bag", "Bags")
            elif s == "kg_per_bag":
                await self.text("90")
            elif s == "sale":
                await self.text("10")
            elif s in ("photo1", "photo2"):
                await self.identity_image()

    async def register_crop(self) -> CropRegistration:
        await self.crop_until("photo2")
        await self.button("review_submit", "Submit")
        return (await self.crops())[-1]


def to_e164_test(wa_id: str) -> str:
    return "+" + wa_id.lstrip("+")


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(
        _env_file=None,
        anthropic_api_key="test", whatsapp_access_token="tok-SECRET", whatsapp_phone_number_id="PNID",
        whatsapp_verify_token=VERIFY_TOKEN, meta_app_secret=APP_SECRET, admin_api_key=ADMIN_KEY,
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'test.db'}", media_local_dir=str(tmp_path / "media"),
        whatsapp_retry_base_delay=0, whatsapp_max_retries=3, rate_limit_per_minute=1000, photo_batch_wait_seconds=0,
        whatsapp_template_farmer_approved="farmer_approved", whatsapp_template_farmer_rejected="farmer_rejected",
        whatsapp_template_farmer_needs_info="farmer_needs_info", whatsapp_template_crop_approved="crop_approved",
        whatsapp_template_crop_rejected="crop_rejected", whatsapp_template_crop_needs_info="crop_needs_info",
        notify_enabled=False, notify_retry_base_seconds=30, notify_max_attempts=3,
    )


@pytest_asyncio.fixture
async def env(settings):
    graph = GraphMock()
    http = httpx.AsyncClient(transport=httpx.MockTransport(graph.handler))
    db = Database(settings.database_url)
    async with db.engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with db.sessionmaker() as s, s.begin():
        await crop_service.sync_master(s)
    wa = WhatsAppService(settings, client=http)
    storage = LocalStorage(settings.media_local_dir)
    claude = FakeClaude(settings)
    container = Container(
        settings=settings, db=db, claude=claude, whatsapp=wa, media=MediaService(settings, wa, storage),
        storage=storage, limiter=RateLimiter(settings.rate_limit_per_minute), ops=OpsNotifier(""),
    )
    app = create_app(container)
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
    e = Env(app, container, graph, claude, client)
    yield e
    await client.aclose()
    await http.aclose()
    await db.dispose()
