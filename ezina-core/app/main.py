"""ezina-core: backend APIs for the Ezina console (accounts, buyers, admin & operations)."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from app.api import (
    admin_buying, admin_crops, admin_farmers, admin_files, admin_matches, admin_prices, auth, buyer, buyer_matches,
    buying_requests, files, internal, reference, staff,
)
from app.config import get_settings
from app.container import Container
from app.jobs import Jobs

log = logging.getLogger("ezina.core")


def create_app(container: Container | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        owned = container is None
        c = container or Container.build(get_settings())
        if owned:
            logging.basicConfig(level=c.settings.log_level)
            if c.settings.is_https and not c.settings.core_secret_key.get_secret_value():
                raise RuntimeError("CORE_SECRET_KEY must be set when CONSOLE_URL is https")
        app.state.container = c
        if owned:  # country facts: ezina_domain/config/countries.yaml → the countries table
            from app import countries
            from ezina_domain.countries import validate_config
            validate_config()
            async with c.db.sessionmaker() as session, session.begin():
                await countries.sync(session)
        jobs = Jobs(c)
        if owned:  # tests run the jobs' functions directly
            jobs.start()
        yield
        await jobs.stop()
        if owned:
            await c.aclose()

    app = FastAPI(title="Ezina Core", version="0.1.0", lifespan=lifespan, docs_url="/api/docs",
                  openapi_url="/api/openapi.json")
    if container is not None:
        app.state.container = container
    for r in (auth.router, buyer.router, staff.router, files.router, admin_farmers.router, admin_crops.router,
              admin_files.router, buying_requests.router, admin_buying.router, reference.router,
              admin_matches.router, buyer_matches.router, admin_prices.router, internal.router):
        app.include_router(r)

    @app.get("/api/health")
    async def health():
        try:
            await app.state.container.db.ping()
            return {"status": "ok", "database": "ok"}
        except Exception:
            log.exception("health check: database unreachable")
            return JSONResponse({"status": "degraded", "database": "unreachable"}, status_code=503)

    return app


app = create_app()
