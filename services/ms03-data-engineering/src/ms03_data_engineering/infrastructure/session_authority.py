"""TLS client for MS07's authoritative session decision.

User-session decisions are never cached: every call asks the authority. Only the short-lived service bearer that
authenticates this service is reused until shortly before it expires, because exchanging the client secret costs an
Argon2id verification on the authority (see packages/vq360-jwt-contract authority.py for the measurements)."""

import json
import ssl
from http.client import HTTPException, HTTPSConnection
from threading import Lock
from time import monotonic
from urllib.parse import urlsplit

from vq360_jwt_contract import (
    INTROSPECTION_CLIENT,
    INTROSPECTION_SERVICE_TTL,
    InvalidAccessToken,
    access_token_key_id,
    access_token_seconds_left,
)

from ms03_data_engineering.configuration.settings import Settings

NETWORK_TIMEOUT = 3
BEARER_MARGIN = 10  # seconds kept between reuse and the expiry of the service bearer
MAX_RESPONSE = 16 * 1024


class AuthorityUnavailable(Exception):
    """The caller could not obtain a trustworthy decision."""


class SessionAuthority:
    """Obtain a fresh service token and session decision over verified TLS."""

    def __init__(self, settings: Settings) -> None:
        origin = urlsplit(settings.authority_origin or "")
        self.host = origin.hostname
        self.port = origin.port
        self.context = ssl.create_default_context(cafile=str(settings.authority_ca_file))
        self.context.minimum_version = ssl.TLSVersion.TLSv1_2
        self.secret_file = settings.authority_secret_file
        self._bearer, self._bearer_until, self._lock = "", 0.0, Lock()

    def _post(self, path: str, body: dict[str, str], *, bearer: str | None = None) -> dict:
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if bearer is not None:
            headers["Authorization"] = f"Bearer {bearer}"
        connection = HTTPSConnection(self.host, self.port, timeout=NETWORK_TIMEOUT, context=self.context)
        try:
            connection.request("POST", f"/v1/internal/{path}", json.dumps(body).encode(), headers)
            with connection.getresponse() as response:
                if response.status != 200 or response.headers.get_content_type() != "application/json":
                    raise AuthorityUnavailable()
                data = response.read(MAX_RESPONSE + 1)
            if len(data) > MAX_RESPONSE:
                raise AuthorityUnavailable()
            result = json.loads(data)
            if not isinstance(result, dict):
                raise AuthorityUnavailable()
            return result
        except (OSError, HTTPException, ValueError, RecursionError):
            raise AuthorityUnavailable() from None
        finally:
            connection.close()

    def _service_bearer(self) -> str:
        with self._lock:
            if (self._bearer and monotonic() < self._bearer_until
                    and access_token_seconds_left(self._bearer) > BEARER_MARGIN):
                return self._bearer
            try:
                secret = self.secret_file.read_text(encoding="utf-8").strip()
            except (OSError, UnicodeError):
                raise AuthorityUnavailable() from None
            exchange = self._post("service-tokens", {"client_id": INTROSPECTION_CLIENT, "client_secret": secret})
            token, ttl = exchange.get("access_token"), exchange.get("expires_in")
            if (not isinstance(token, str) or type(ttl) is not int or not 0 < ttl <= INTROSPECTION_SERVICE_TTL
                    or exchange.get("token_type") != "Bearer"):
                raise AuthorityUnavailable()
            try:
                access_token_key_id(token)
            except InvalidAccessToken:
                raise AuthorityUnavailable() from None
            self._bearer, self._bearer_until = token, monotonic() + max(0, ttl - BEARER_MARGIN)
            return token

    def _forget_bearer(self) -> None:
        with self._lock:
            self._bearer, self._bearer_until = "", 0.0

    def check(self, user_token: str) -> tuple[bool, bool]:
        """Return the live decision or raise on any transport or contract error (fail closed)."""
        token = self._service_bearer()
        try:
            decision = self._post("introspection", {"token": user_token}, bearer=token)
        except AuthorityUnavailable:
            self._forget_bearer()  # the bearer may have been rejected: authenticate again on the next call
            raise
        if decision.keys() == {"active"} and decision["active"] is False:
            return False, False
        if decision.keys() == {"active", "write_allowed"} and decision["active"] is True:
            if type(decision["write_allowed"]) is bool:
                return True, decision["write_allowed"]
        raise AuthorityUnavailable()
