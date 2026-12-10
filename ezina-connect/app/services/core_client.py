"""Client for ezina-core's internal API (service token). Used for a farmer's answer to a buyer match: ezina-core
owns the matches and their state; ezina-connect only relays the button the farmer tapped."""
from __future__ import annotations

import logging

import httpx

from app.config import Settings

log = logging.getLogger("ezina.core_client")


class CoreError(Exception):
    def __init__(self, status: int, code: str):
        super().__init__(code)
        self.status, self.code = status, code


class CoreClient:
    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None):
        self.s = settings
        self.client = client or httpx.AsyncClient(timeout=10)

    async def farmer_response(self, match_id: str, wa_id: str, response: str) -> dict:
        """Returns ezina-core's answer ({match_id, status, farmer_response}); raises CoreError (status 0 = not
        reachable / not configured)."""
        token = self.s.core_internal_token.get_secret_value()
        if not token:
            raise CoreError(0, "not_configured")
        url = f"{self.s.core_internal_url.rstrip('/')}/internal/matches/{match_id}/farmer-response"
        try:
            r = await self.client.post(url, json={"wa_id": wa_id, "response": response},
                                       headers={"Authorization": f"Bearer {token}"})
        except httpx.HTTPError as e:
            log.warning("ezina-core not reachable", extra={"error": type(e).__name__})
            raise CoreError(0, "unreachable") from None
        if r.status_code == 200:
            return r.json()
        try:
            detail = r.json().get("detail")
            code = detail.get("code") if isinstance(detail, dict) else str(detail)
        except ValueError:
            code = "error"
        log.info("match response refused by ezina-core", extra={"status": r.status_code, "code": code})
        raise CoreError(r.status_code, code or "error")

    async def aclose(self) -> None:
        await self.client.aclose()
