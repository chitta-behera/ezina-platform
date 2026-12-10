"""Google sign-in: OAuth 2.0 authorization code flow with PKCE, state and nonce (OpenID Connect).

The ID token comes straight from Google's token endpoint over TLS (server to server), so per OpenID Connect Core
3.1.3.7 its signature need not be checked again; its issuer, audience, expiry, nonce and email_verified are checked.
"""
from __future__ import annotations

import base64
import hashlib
import json
import secrets
import time
from dataclasses import dataclass
from urllib.parse import urlencode

import httpx

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
ISSUERS = {"https://accounts.google.com", "accounts.google.com"}


class GoogleError(Exception):
    pass


@dataclass
class GoogleUser:
    sub: str
    email: str
    first_name: str
    last_name: str


def pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def authorize_url(client_id: str, redirect_uri: str, state: str, nonce: str, challenge: str) -> str:
    return AUTH_URL + "?" + urlencode({
        "client_id": client_id, "redirect_uri": redirect_uri, "response_type": "code", "scope": "openid email profile",
        "state": state, "nonce": nonce, "code_challenge": challenge, "code_challenge_method": "S256",
        "prompt": "select_account",
    })


def _claims(id_token: str) -> dict:
    try:
        payload = id_token.split(".")[1]
        return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except (IndexError, ValueError) as e:
        raise GoogleError("malformed id_token") from e


async def exchange(http: httpx.AsyncClient, *, client_id: str, client_secret: str, redirect_uri: str, code: str,
                   verifier: str, nonce: str) -> GoogleUser:
    r = await http.post(TOKEN_URL, data={
        "code": code, "client_id": client_id, "client_secret": client_secret, "redirect_uri": redirect_uri,
        "grant_type": "authorization_code", "code_verifier": verifier,
    }, timeout=15)
    if r.status_code != 200:
        raise GoogleError(f"token endpoint {r.status_code}")
    c = _claims(r.json().get("id_token") or "")
    if c.get("iss") not in ISSUERS or c.get("aud") != client_id or int(c.get("exp", 0)) < time.time():
        raise GoogleError("id_token issuer, audience or expiry")
    if c.get("nonce") != nonce:
        raise GoogleError("nonce mismatch")
    if not c.get("email") or c.get("email_verified") not in (True, "true"):
        raise GoogleError("email not verified by Google")
    first = (c.get("given_name") or c.get("name") or c["email"].split("@")[0]).strip()[:100]
    last = (c.get("family_name") or "").strip()[:100]
    return GoogleUser(sub=str(c["sub"]), email=c["email"].lower(), first_name=first, last_name=last)
