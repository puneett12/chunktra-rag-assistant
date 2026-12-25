"""Continue with Google: OpenID Connect, the "authorization code" way, with PKCE.

The browser goes to Google and comes back with a one-time code. Python swaps it
for the person's identity directly with Google. Three random values, kept in a
short-lived cookie, tie the answer to the browser that asked:
  state     the reply belongs to a login this browser started
  nonce     the identity was made for this login
  verifier  a stolen code is useless without it
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from urllib.parse import urlencode

import httpx

from app.config import settings

AUTHORIZE = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN = "https://oauth2.googleapis.com/token"
ISSUERS = ("https://accounts.google.com", "accounts.google.com")


class GoogleError(Exception):
    """The sign-in could not be completed."""


def enabled() -> bool:
    return bool(settings.google_client_id and settings.google_client_secret.get_secret_value())


def _redirect_uri() -> str:
    return f"{settings.site_origin}/api/auth/google/callback"


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def start() -> tuple[str, str]:
    """Where to send the browser, and what it must bring back in a cookie."""
    state, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(3))
    url = AUTHORIZE + "?" + urlencode({
        "client_id": settings.google_client_id,
        "redirect_uri": _redirect_uri(),
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "nonce": nonce,
        "code_challenge": _b64(hashlib.sha256(verifier.encode()).digest()),
        "code_challenge_method": "S256",
        "prompt": "select_account",
    })
    return url, f"{state}.{nonce}.{verifier}"


def finish(code: str | None, state: str | None, kept: str | None) -> dict:
    """The person's Google id, email and name. Raises GoogleError if in any doubt."""
    parts = (kept or "").split(".")
    if not code or not state or len(parts) != 3:
        raise GoogleError("incomplete reply")
    expected_state, nonce, verifier = parts
    if not hmac.compare_digest(state.encode(), expected_state.encode()):
        raise GoogleError("state does not match")
    try:
        reply = httpx.post(TOKEN, timeout=10, data={
            "code": code,
            "client_id": settings.google_client_id,
            "client_secret": settings.google_client_secret.get_secret_value(),
            "redirect_uri": _redirect_uri(),
            "grant_type": "authorization_code",
            "code_verifier": verifier,
        })
        reply.raise_for_status()
        # This came straight from Google over HTTPS, not through the browser, so the
        # OpenID Connect rules (3.1.3.7) let the connection stand in for the signature
        payload = reply.json()["id_token"].split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        good = (claims["iss"] in ISSUERS
                and claims["aud"] == settings.google_client_id
                and claims["exp"] > time.time()
                and hmac.compare_digest(claims["nonce"].encode(), nonce.encode())
                and claims["email_verified"] is True)
        person = {"google_id": str(claims["sub"]), "email": str(claims["email"]),
                  "name": claims.get("name") or ""}
    except (httpx.HTTPError, KeyError, ValueError, TypeError, IndexError, AttributeError) as e:
        raise GoogleError(f"unusable reply ({type(e).__name__})") from None
    if not good:
        raise GoogleError("identity did not pass the checks")
    return person
