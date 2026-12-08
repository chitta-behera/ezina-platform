"""A minimal Ops review page (/ops): farmers and crops with file previews, and the review actions.

Static HTML + JS only. The page holds no secret: the Ops user types the ADMIN_API_KEY, kept in the browser tab's
sessionStorage and sent as X-API-Key to the admin API. Files load through the signed links the admin API returns.
"""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse

router = APIRouter(include_in_schema=False)
STATIC = Path(__file__).resolve().parent.parent / "static" / "ops"
CSP = ("default-src 'self'; img-src 'self'; frame-src 'self'; script-src 'self'; style-src 'self'; "
       "object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
HEADERS = {"Content-Security-Policy": CSP, "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store",
           "Referrer-Policy": "no-referrer"}


@router.get("/ops")
async def ops_page():
    return FileResponse(STATIC / "index.html", media_type="text/html", headers=HEADERS)


@router.get("/ops/{name}")
async def ops_asset(name: str):
    types = {"app.js": "text/javascript", "app.css": "text/css"}
    if name not in types:
        return FileResponse(STATIC / "index.html", media_type="text/html", headers=HEADERS, status_code=404)
    return FileResponse(STATIC / name, media_type=types[name], headers=HEADERS)
