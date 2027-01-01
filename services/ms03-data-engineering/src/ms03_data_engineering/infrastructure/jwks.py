"""Bounded cache for MS07 public keys."""

from __future__ import annotations

import json
from http.client import HTTPException
from ssl import SSLContext
from threading import Lock
from time import monotonic
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, HTTPSHandler, ProxyHandler, Request, build_opener

from jwt.exceptions import PyJWTError
from vq360_jwt_contract import AccessTokenVerifier, Audience, InvalidAccessToken, Principal, access_token_key_id

CACHE_TTL = 60
REFRESH_INTERVAL = 5
NETWORK_TIMEOUT = 2
MAX_JWKS_BYTES = 32 * 1024
MAX_JWKS_KEYS = 16


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class SigningKeysUnavailable(InvalidAccessToken):
    """A key could not be checked because the configured JWKS source failed."""


class JwksCache:
    """Verify MS03 tokens using the configured JWKS URL and issuer."""

    def __init__(self, issuer: str, url: str, context: SSLContext | None = None) -> None:
        self._issuer = issuer
        self._url = url
        self._opener = build_opener(ProxyHandler({}), _NoRedirect(), HTTPSHandler(context=context))
        self._lock = Lock()
        self._snapshot: tuple[float, AccessTokenVerifier] | None = None
        self._next_refresh = 0.0
        self._fetch_failed = False

    def _fetch(self) -> AccessTokenVerifier:
        request = Request(self._url, headers={"Accept": "application/json"})
        try:
            with self._opener.open(request, timeout=NETWORK_TIMEOUT) as response:
                data = response.read(MAX_JWKS_BYTES + 1)
        except HTTPError as exc:
            exc.close()
            raise
        if len(data) > MAX_JWKS_BYTES:
            raise ValueError("JWKS exceeds the response size limit")
        jwks = json.loads(data)
        if not isinstance(jwks, dict) or not isinstance(jwks.get("keys"), list) or not 0 < len(jwks["keys"]) <= MAX_JWKS_KEYS:
            raise ValueError("Invalid JWKS key set")
        return AccessTokenVerifier.from_jwks(self._issuer, jwks)

    def _fresh_verifier(self, kid: str) -> AccessTokenVerifier | None:
        snapshot = self._snapshot
        if snapshot is None:
            return None
        expires, verifier = snapshot
        return verifier if monotonic() < expires and verifier.has_key(kid) else None

    def _verifier(self, kid: str) -> AccessTokenVerifier:
        verifier = self._fresh_verifier(kid)
        if verifier is not None:
            return verifier
        with self._lock:
            verifier = self._fresh_verifier(kid)
            if verifier is not None:
                return verifier
            if monotonic() >= self._next_refresh:
                try:
                    verifier = self._fetch()
                    self._snapshot = (monotonic() + CACHE_TTL, verifier)
                    self._fetch_failed = False
                except (OSError, HTTPException, ValueError, PyJWTError, TypeError, KeyError, AttributeError, RecursionError):
                    # A failed refresh leaves still-fresh keys available for existing traffic.
                    self._fetch_failed = True
                finally:
                    self._next_refresh = monotonic() + REFRESH_INTERVAL
            verifier = self._fresh_verifier(kid)
            if verifier is None:
                if self._fetch_failed:
                    raise SigningKeysUnavailable("Signing keys unavailable")
                raise InvalidAccessToken("Signing key unavailable")
            return verifier

    def verify(self, token: str) -> Principal:
        """Select the key using only the configured URL and verify the token."""
        return self._verifier(access_token_key_id(token)).verify(token, Audience.DATASETS)
