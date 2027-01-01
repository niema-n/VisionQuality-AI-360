"""Resolve service-specific access tokens against trusted MS07 public keys."""

import json
import logging
from http.client import HTTPException
from threading import Lock
from time import monotonic
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from jwt import PyJWTError

from . import AccessTokenVerifier, Audience, InvalidAccessToken, Principal, access_token_key_id

LOGGER = logging.getLogger("vq360.jwks")
CACHE_SECONDS = 60
REFRESH_INTERVAL = 5
PREFETCH_SECONDS = 30  # refresh this long before the key set expires; the old set is kept (never beyond its lifetime)
MAX_BYTES = 32 * 1024
MAX_KEYS = 16


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class TokenVerifier:
    def __init__(self, issuer: str, jwks_url: str, audience: Audience) -> None:
        self._issuer, self._url = issuer, jwks_url
        self._audience = audience
        self._opener = build_opener(ProxyHandler({}), _NoRedirect())
        self._lock = Lock()
        self._keys: AccessTokenVerifier | None = None
        self._expires = self._next_refresh = 0.0

    def _fetch(self):
        request = Request(self._url, headers={"Accept": "application/json"})
        with self._opener.open(request, timeout=2) as response:
            content = response.read(MAX_BYTES + 1)
        if len(content) > MAX_BYTES:
            raise ValueError("Excessive JWKS size")
        payload = json.loads(content)
        if (not isinstance(payload, dict) or not isinstance(payload.get("keys"), list)
                or not 0 < len(payload["keys"]) <= MAX_KEYS):
            raise ValueError("Invalid JWKS")
        return AccessTokenVerifier.from_jwks(self._issuer, payload)

    def _known(self, kid: str, now: float):
        keys = self._keys
        return keys if keys is not None and now < self._expires and keys.has_key(kid) else None

    def verify(self, token: str) -> Principal:
        kid = access_token_key_id(token)
        with self._lock:
            now = monotonic()
            keys = self._known(kid, now)
            due = keys is None or now >= self._expires - PREFETCH_SECONDS
            if due and now >= self._next_refresh:
                try:
                    self._keys = self._fetch()
                    self._expires = monotonic() + CACHE_SECONDS
                except (OSError, HTTPException, PyJWTError, KeyError, TypeError, ValueError, AttributeError,
                        RecursionError) as error:
                    # Diagnostic only: the failure class and how long the verifier will refuse unknown keys.
                    LOGGER.warning("JWKS refresh failed kind=%s retry_in_s=%d", type(error).__name__, REFRESH_INTERVAL)
                finally:
                    self._next_refresh = monotonic() + REFRESH_INTERVAL
                keys = self._known(kid, monotonic())
        if keys is None:
            raise InvalidAccessToken("Signing key unavailable")
        return keys.verify(token, self._audience)
