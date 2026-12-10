"""Test setup: a temporary SQLite database, emails captured in Mailer.outbox, Google mocked with httpx.MockTransport."""
from __future__ import annotations

import base64
import json
import re
import time
import uuid

import httpx
import pytest

from app.config import Settings
from app.container import Container
from app.database import Base, Database
import ezina_domain.models  # noqa: F401
from ezina_domain.database import Base as DomainBase
from app.mailer import Mailer
from app.main import create_app
from app.storage import LocalStorage

CONSOLE = "http://localhost:3001"
PASSWORD = "Harvest2026x"


def fake_id_token(**claims) -> str:
    def enc(d):
        return base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()
    return f"{enc({'alg': 'RS256'})}.{enc(claims)}.sig"


class GoogleMock:
    """Stands in for Google's token endpoint. `claims` is what the next ID token says."""

    def __init__(self):
        self.claims: dict = {}
        self.requests: list[dict] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        form = dict(x.split("=", 1) for x in request.content.decode().split("&"))
        self.requests.append(form)
        return httpx.Response(200, json={"id_token": fake_id_token(**self.claims), "access_token": "x"})


class Env:
    def __init__(self, client: httpx.AsyncClient, c: Container, google: GoogleMock):
        self.client, self.c, self.google = client, c, google

    @property
    def emails(self):
        return self.c.mailer.outbox

    def last_link_token(self) -> str:
        return re.search(r"token=([\w-]+)", self.emails[-1].link).group(1)

    async def signup(self, email="amina@agro.co.ke", first="Amina", last="Otieno", password=PASSWORD, **kw):
        body = {"first_name": first, "last_name": last, "email": email, "password": password,
                "confirm_password": kw.pop("confirm", password), "accept_terms": kw.pop("terms", True)}
        return await self.client.post("/api/auth/signup", json=body)

    async def verified_buyer(self, email="amina@agro.co.ke"):
        assert (await self.signup(email=email)).status_code == 201
        r = await self.client.post("/api/auth/verify-email", json={"token": self.last_link_token()})
        assert r.status_code == 200, r.text
        return r.json()

    async def signin(self, email, password=PASSWORD):
        return await self.client.post("/api/auth/signin", json={"email": email, "password": password})

    async def admin(self, email="admin@ezina.ai"):
        assert await _create_admin(self.c, email) == "created"
        self.client.cookies.clear()
        r = await self.signin(email)
        assert r.status_code == 200, r.text
        return r.json()

    async def staff(self, role: str = "operation", email: str | None = None):
        """Sign in as a new admin / operation user (created directly in the database)."""
        from app.database import utcnow
        from app.models import User
        from app.security import hash_password
        email = email or f"{role}-{uuid.uuid4().hex[:8]}@ezina.ai"
        async with self.c.db.sessionmaker() as s, s.begin():
            s.add(User(email=email, first_name=role.title(), last_name="User", role=role,
                       password_hash=hash_password(PASSWORD), email_verified_at=utcnow()))
        self.client.cookies.clear()
        r = await self.signin(email)
        assert r.status_code == 200, r.text
        return r.json()

    async def upload(self, kind, data: bytes, name="doc.jpg", ctype="image/jpeg"):
        return await self.client.post("/api/buyer/documents", data={"kind": kind}, files={"file": (name, data, ctype)})


async def _create_admin(c: Container, email: str) -> str:
    from app.accounts import user_by_email
    from app.database import utcnow
    from app.models import Role, User
    from app.security import hash_password
    async with c.db.sessionmaker() as s, s.begin():
        if await user_by_email(s, email):
            return "exists"
        s.add(User(email=email, first_name="Ada", last_name="Admin", role=Role.ADMIN.value,
                   password_hash=hash_password(PASSWORD), email_verified_at=utcnow()))
    return "created"


@pytest.fixture
def settings(tmp_path):
    return Settings(_env_file=None, database_url=f"sqlite+aiosqlite:///{tmp_path / 'core.db'}", console_url=CONSOLE,
                    core_secret_key="test-secret-key", core_media_dir=str(tmp_path / "media"),
                    google_client_id="gid.apps.googleusercontent.com", google_client_secret="gsecret",
                    media_local_dir=str(tmp_path / "wa_media"), identity_local_dir=str(tmp_path / "wa_identity"))


@pytest.fixture
async def env(settings):
    google = GoogleMock()
    c = Container(settings=settings, db=Database(settings.database_url), mailer=Mailer(settings),
                  storage=LocalStorage(settings.core_media_dir),
                  http=httpx.AsyncClient(transport=httpx.MockTransport(google.handler)))
    async with c.db.engine.begin() as conn:
        await conn.run_sync(DomainBase.metadata.create_all)  # first: core tables point at crops
        await conn.run_sync(Base.metadata.create_all)
    app = create_app(c)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=CONSOLE,
                                 headers={"Origin": CONSOLE}) as client:
        yield Env(client, c, google)
    await c.aclose()


def now() -> int:
    return int(time.time())
