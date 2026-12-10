"""Long-lived services for the app (built once at startup; tests inject their own)."""
from __future__ import annotations

from dataclasses import dataclass, field

import httpx

from app.config import Settings
from app.database import Database
from app.mailer import Mailer
from app.storage import LocalStorage
from ezina_domain.storage import StorageBackend, get_identity_storage, get_storage


@dataclass
class Container:
    settings: Settings
    db: Database
    mailer: Mailer
    storage: LocalStorage  # buyer documents
    http: httpx.AsyncClient = field(default_factory=lambda: httpx.AsyncClient(timeout=15))
    media: StorageBackend | None = None  # farmer / crop files written by ezina-connect
    identity: StorageBackend | None = None  # ID photos and selfies (separate private storage)

    def __post_init__(self) -> None:
        ms = self.settings.media_settings
        self.media = self.media or get_storage(ms)
        self.identity = self.identity or get_identity_storage(ms)

    @classmethod
    def build(cls, settings: Settings) -> "Container":
        return cls(settings=settings, db=Database(settings.database_url), mailer=Mailer(settings),
                   storage=LocalStorage(settings.core_media_dir))

    async def aclose(self) -> None:
        await self.http.aclose()
        await self.db.dispose()
