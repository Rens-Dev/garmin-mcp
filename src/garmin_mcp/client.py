"""Thin wrapper around python-garminconnect: lazy session, Keychain persistence,
throttling and clear error messages. Never logs in with a password by itself."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Any, TypeVar

from garminconnect import (
    Garmin,
    GarminConnectAuthenticationError,
    GarminConnectConnectionError,
    GarminConnectTooManyRequestsError,
)
from garminconnect.exceptions import GarminConnectConsentRequiredError, GarminConnectNotFoundError

from . import auth
from .units import InputError

T = TypeVar("T")

LOGIN_HINT = "Run in Terminal: garmin-mcp login (once, with MFA). Then try again."


class GarminError(Exception):
    """Error with a message for the model, including a suggested fix."""


def _status(e: Exception) -> int | None:
    resp = getattr(e, "response", None)
    code = getattr(resp, "status_code", None)
    if isinstance(code, int):
        return code
    msg = str(e)
    if msg.startswith("API Error "):
        try:
            return int(msg.split()[2])
        except (IndexError, ValueError):
            return None
    return None


def explain(e: Exception) -> GarminError:
    """Map library exceptions to actionable messages."""
    if isinstance(e, GarminError):
        return e
    if isinstance(e, InputError):
        return GarminError(str(e))
    if isinstance(e, GarminConnectAuthenticationError):
        return GarminError(f"Not logged in, or the token expired or was revoked. {LOGIN_HINT}")
    status = _status(e)
    if isinstance(e, GarminConnectTooManyRequestsError) or status in (427, 429):
        return GarminError(
            "Garmin is limiting requests (rate limit, HTTP 429). Wait 15 to 60 minutes "
            "and do not keep retrying: that makes the block last longer."
        )
    if isinstance(e, GarminConnectNotFoundError) or status == 404:
        return GarminError("Not found (404). Check the ID with list_workouts, list_calendar or list_activities.")
    if isinstance(e, GarminConnectConsentRequiredError) or status == 412:
        return GarminError(
            "Garmin wants your consent before uploads. Open Garmin Connect (web or app), "
            "accept the notice about data import and try again."
        )
    msg = str(e)
    if "Sub-Category" in msg or "Category" in msg and status == 400:
        return GarminError(f"Garmin does not know this exercise ({msg}). Find the right code with search_exercises.")
    if status == 403:
        return GarminError(
            "Garmin refused access (403). It may be blocking this client. "
            "Update the library: `uv lock --upgrade-package garminconnect && uv sync`, then log in again."
        )
    if status == 400:
        return GarminError(f"Garmin rejected the request (400): {msg}. Check the input (dry_run shows what would be written).")
    if isinstance(e, GarminConnectConnectionError):
        return GarminError(f"Connection error with Garmin: {msg}. Try again later.")
    return GarminError(f"Unexpected error: {type(e).__name__}: {msg}")


class GarminService:
    """One Garmin session per server process."""

    MIN_INTERVAL = 0.4  # seconds between calls

    def __init__(self, factory: Callable[[], Garmin] = Garmin):
        self._factory = factory
        self._api: Garmin | None = None
        self._lock = threading.RLock()
        self._last_call = 0.0
        self._saved: str | None = None

    def _connect(self) -> Garmin:
        tokens = auth.load_tokens()
        if not tokens:
            raise GarminError(f"Not logged in. {LOGIN_HINT}")
        api = self._factory()  # no username/password: never a password login
        try:
            api.login(tokenstore=tokens)
        except Exception as e:  # noqa: BLE001
            raise explain(e) from None
        self._saved = tokens
        self._persist(api)
        return api

    def _persist(self, api: Garmin) -> None:
        """Write refreshed tokens back to the Keychain."""
        try:
            current = api.client.dumps()
        except Exception:  # noqa: BLE001
            return
        if current and current != self._saved and '"di_token": null' not in current:
            auth.save_tokens(current)
            self._saved = current

    def call(self, fn: Callable[[Garmin], T]) -> T:
        with self._lock:
            if self._api is None:
                self._api = self._connect()
            wait = self.MIN_INTERVAL - (time.monotonic() - self._last_call)
            if wait > 0:
                time.sleep(wait)
            try:
                return fn(self._api)
            except GarminConnectAuthenticationError as e:
                self._api = None
                raise explain(e) from None
            except Exception as e:  # noqa: BLE001
                raise explain(e) from None
            finally:
                self._last_call = time.monotonic()
                if self._api is not None:
                    self._persist(self._api)

    # convenience
    def get(self, path: str, **params: Any) -> Any:
        return self.call(lambda g: g.connectapi(path, params=params or None))
