"""FastAPI application factory."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from ezina_domain import countries
from app.api import webhook, whatsapp
from app.config import BASE_DIR, get_settings
from app.logging_config import setup_logging
from app.services.container import Container
from app.services.message_processor import MessageProcessor
from app.services.review_notifier import ReviewNotifier
from app.services import crop_service
from app.workflows import crop_catalog

log = logging.getLogger("ezina.app")


def use_env_files_for_id_verify() -> None:
    """ezina_id_verify reads only `.env` in the working directory: on a server started from ezina-connect/ it missed
    the repo-root .env (AWS_REGION, FACE_* thresholds, LLM_FALLBACK_ENABLED...). Give it the same files as this app
    (environment variables still win)."""
    from ezina_id_verify.config import Settings as VerifySettings, set_settings

    vs = VerifySettings(_env_file=(BASE_DIR.parent / ".env", BASE_DIR / ".env"))
    set_settings(vs)
    log.info("id verify settings", extra={"aws_region": vs.aws_region, "llm_fallback": vs.llm_fallback_enabled})


def create_app(container: Container | None = None) -> FastAPI:
    """`container` can be injected (tests); otherwise it is built from settings on startup."""

    countries.validate_config()  # fail at startup, clearly, if ezina_domain/config/countries.yaml is malformed
    crop_catalog.validate_config()  # ... or config/crops.yaml

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        owned = container is None
        c = container or Container.build(get_settings())
        if owned:
            setup_logging(c.settings.log_level, c.settings.is_production)
            use_env_files_for_id_verify()
        app.state.container = c
        app.state.processor = MessageProcessor(c)
        async with c.db.sessionmaker() as s, s.begin():
            await crop_service.sync_master(s)  # config/crops.yaml -> crops / crop_varieties
        await app.state.processor.recover()  # don't lose messages across restarts
        app.state.notifier = ReviewNotifier(c)
        app.state.notifier.start()  # Ops decisions recorded by ezina-core -> WhatsApp
        yield
        await app.state.notifier.stop()
        await app.state.processor.drain()
        if owned:
            await c.aclose()

    app = FastAPI(title="Ezina Connect", version="0.1.0", lifespan=lifespan)
    if container is not None:  # allow use without running lifespan (ASGITransport in tests)
        app.state.container = container
        app.state.processor = MessageProcessor(container)

    app.include_router(webhook.router)
    app.include_router(whatsapp.router)
    # The Ops review API (farmers, crops, files) and the /ops page moved to ezina-core / ezina-console.

    @app.get("/health")
    async def health():
        c: Container = app.state.container
        try:
            await c.db.ping()
            return {"status": "ok", "database": "ok"}
        except Exception:
            log.exception("health check: database unreachable")
            return JSONResponse({"status": "degraded", "database": "unreachable"}, status_code=503)

    return app


app = create_app()
