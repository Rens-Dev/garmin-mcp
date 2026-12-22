"""Token storage in the macOS Keychain. Tokens never go to files or logs."""

from __future__ import annotations

import base64
import json
import os
import secrets
from datetime import datetime
from typing import Any

import keyring

from .constants import TZ

SERVICE = "garmin-mcp"
TOKENS_ACCOUNT = "garmin-tokens"
HTTP_KEY_ACCOUNT = "http-bearer"


def load_tokens() -> str | None:
    return keyring.get_password(SERVICE, TOKENS_ACCOUNT)


def save_tokens(token_json: str) -> None:
    json.loads(token_json)  # refuse to store garbage
    keyring.set_password(SERVICE, TOKENS_ACCOUNT, token_json)


def delete_tokens() -> bool:
    try:
        keyring.delete_password(SERVICE, TOKENS_ACCOUNT)
        return True
    except keyring.errors.PasswordDeleteError:
        return False


def http_bearer(create: bool = False) -> str | None:
    """Secret for the HTTP (tunnel) mode. GARMIN_MCP_TOKEN overrides the Keychain."""
    env = os.getenv("GARMIN_MCP_TOKEN")
    if env:
        return env
    key = keyring.get_password(SERVICE, HTTP_KEY_ACCOUNT)
    if key is None and create:
        key = secrets.token_urlsafe(32)
        keyring.set_password(SERVICE, HTTP_KEY_ACCOUNT, key)
    return key


def _jwt_payload(token: str | None) -> dict[str, Any] | None:
    if not token or token.count(".") < 2:
        return None
    try:
        part = token.split(".")[1]
        return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
    except Exception:
        return None


def _exp(token: str | None) -> datetime | None:
    p = _jwt_payload(token)
    if p and isinstance(p.get("exp"), int | float):
        return datetime.fromtimestamp(p["exp"], TZ)
    return None


def token_status(token_json: str | None = None) -> dict:
    """Offline status from the stored tokens (no network call)."""
    raw = token_json if token_json is not None else load_tokens()
    if not raw:
        return {
            "logged_in": False,
            "message": "Not logged in. Run in Terminal: garmin-mcp login",
        }
    data = json.loads(raw)
    now = datetime.now(TZ)
    access_exp = _exp(data.get("di_token"))
    refresh_exp = _exp(data.get("di_refresh_token"))
    out: dict[str, Any] = {
        "logged_in": bool(data.get("di_token")),
        "access_token_valid_until": access_exp.isoformat(timespec="minutes") if access_exp else None,
        "access_token_expired": bool(access_exp and access_exp <= now),
        "refresh_token_valid_until": refresh_exp.isoformat(timespec="minutes") if refresh_exp else "unknown",
        "note": "The access token is renewed automatically with the refresh token. "
                "Logging in again is only needed when the refresh token expires or is revoked.",
    }
    if refresh_exp and refresh_exp <= now:
        out["logged_in"] = False
        out["message"] = "Refresh token expired. Run in Terminal: garmin-mcp login"
    return out
