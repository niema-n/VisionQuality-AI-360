"""Obtain uncached authoritative session decisions over MS07 TLS.

Session decisions are never cached: every call asks the authority, so a revoked session is refused at once. Only the
short-lived service bearer (<= 60 s) that authenticates this caller to the authority is reused until shortly before
it expires: exchanging the client secret costs an Argon2id verification on the authority, and doing it on every call
made each protected write exceed the 3 s socket timeout on a loaded host."""

import json
import ssl
from http.client import HTTPException, HTTPSConnection
from pathlib import Path
from threading import Lock
from time import monotonic
from urllib.parse import urlsplit

from . import (
    INTROSPECTION_SERVICE_TTL,
    InvalidAccessToken,
    access_token_key_id,
    access_token_seconds_left,
)

MAX_RESPONSE = 16 * 1024
BEARER_MARGIN = 10  # seconds kept between reuse and the expiry of the service bearer


class AuthorityError(Exception):
    def __init__(self, code: str, status: int):
        super().__init__(code)
        self.code, self.status = code, status


class SessionAuthority:
    def __init__(self, origin: str, ca_file: Path, secret_file: Path, client_id: str, endpoint: str):
        url = urlsplit(origin)
        if (url.scheme != "https" or not url.hostname or url.path not in {"", "/"}
                or url.username is not None or url.query or url.fragment):
            raise ValueError("An HTTPS session authority origin is required")
        self.host, self.port, self.secret = url.hostname, url.port, secret_file
        self.client_id, self.endpoint = client_id, endpoint
        self.context = ssl.create_default_context(cafile=str(ca_file))
        self.context.minimum_version = ssl.TLSVersion.TLSv1_2
        self._bearer, self._bearer_until, self._lock = "", 0.0, Lock()

    def _post(self, path, body, bearer=None):
        connection = HTTPSConnection(self.host, self.port, timeout=3, context=self.context)
        try:
            headers = {"Content-Type": "application/json", "Accept": "application/json"}
            if bearer is not None:
                headers["Authorization"] = f"Bearer {bearer}"
            connection.request("POST", f"/v1/internal/{path}", json.dumps(body).encode(), headers)
            with connection.getresponse() as response:
                if response.status != 200 or response.headers.get_content_type() != "application/json":
                    raise AuthorityError("session_authority_unavailable", 503)
                data = response.read(MAX_RESPONSE + 1)
            if len(data) > MAX_RESPONSE:
                raise ValueError("response limit")
            value = json.loads(data)
            if not isinstance(value, dict):
                raise ValueError("invalid response")
            return value
        except (OSError, HTTPException, ValueError, RecursionError):
            raise AuthorityError("session_authority_unavailable", 503) from None
        finally:
            connection.close()

    def _service_bearer(self) -> str:
        with self._lock:
            if (self._bearer and monotonic() < self._bearer_until
                    and access_token_seconds_left(self._bearer) > BEARER_MARGIN):
                return self._bearer
            try:
                secret = self.secret.read_text(encoding="utf-8").strip()
                exchange = self._post("service-tokens", {"client_id": self.client_id, "client_secret": secret})
                bearer, ttl = exchange["access_token"], exchange["expires_in"]
                if (type(ttl) is not int or not 0 < ttl <= INTROSPECTION_SERVICE_TTL
                        or exchange.get("token_type") != "Bearer"):
                    raise ValueError
                access_token_key_id(bearer)
            except (OSError, ValueError, TypeError, KeyError, InvalidAccessToken):
                raise AuthorityError("session_authority_unavailable", 503) from None
            self._bearer, self._bearer_until = bearer, monotonic() + max(0, ttl - BEARER_MARGIN)
            return bearer

    def _forget_bearer(self) -> None:
        with self._lock:
            self._bearer, self._bearer_until = "", 0.0

    def require(self, token: str, permission: str) -> None:
        bearer = self._service_bearer()
        try:
            decision = self._post(self.endpoint, {"token": token, "permission": permission}, bearer)
        except AuthorityError:
            self._forget_bearer()  # the bearer may have been rejected: authenticate again on the next call
            raise
        if decision.keys() == {"active"} and decision["active"] is False:
            raise AuthorityError("inactive_session", 401)
        if decision.keys() == {"active", "write_allowed"} and decision["active"] is True:
            if decision["write_allowed"] is True:
                return
            if decision["write_allowed"] is False:
                raise AuthorityError("insufficient_permissions", 403)
        raise AuthorityError("session_authority_unavailable", 503)
