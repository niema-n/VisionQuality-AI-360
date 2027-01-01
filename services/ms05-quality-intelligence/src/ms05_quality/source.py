# ruff: noqa: E501
"""Read anonymous inspection facts from MS01 with a dedicated machine identity."""

import json
from pathlib import Path
from time import monotonic
from typing import Annotated, Literal
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from pydantic import BaseModel, Field, FiniteFloat, ValidationError
from vq360_jwt_contract import MS05_ANALYTICS_CLIENT, InvalidAccessToken, access_token_key_id, access_token_seconds_left

PAGE = 200
MAX_PAGES = 500


class SourceError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class Fact(BaseModel):
    id: str
    product: Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,39}$")]
    source: Literal["operational", "qualification"]
    created_at: str
    updated_at: str
    revision: int
    verdict: Literal["normal", "defect", "unresolved"] | None
    defect_type: str | None
    reviewed_at: str | None
    model: str
    model_version: str
    registry_version: int | None
    qualification: str
    decision: str
    above_threshold: bool
    raw_score: FiniteFloat
    image_threshold: FiniteFloat
    inference_ms: FiniteFloat
    width: int
    height: int
    brightness: FiniteFloat
    contrast: FiniteFloat
    red: int
    green: int
    blue: int


class VideoEvent(BaseModel):
    session_id: Annotated[str, Field(pattern=r"^[0-9a-f]{16}$")]
    seq: Annotated[int, Field(ge=1)]
    type: Annotated[str, Field(pattern=r"^[a-z_]{1,32}$")]
    track_id: int | None
    label: str | None
    frame: int | None
    detail: dict
    origin: Literal["simulation", "physical_unverified"]
    persisted_at: str


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def origin(value):
    parsed = urlsplit(value)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.path not in {"", "/"}:
        raise ValueError("Invalid upstream origin")
    return value.rstrip("/")


class Ms01Source:
    def __init__(self, auth: str, inspections: str, secret_directory: Path):
        self.auth, self.inspections, self.secret = origin(auth), origin(inspections), secret_directory
        self._token, self._expires = "", 0.0
        self._opener = build_opener(ProxyHandler({}), NoRedirect())

    def _json(self, request):
        try:
            with self._opener.open(request, timeout=10) as response:
                payload = response.read(4 * 1024 * 1024 + 1)
            if len(payload) > 4 * 1024 * 1024:
                raise ValueError("Upstream response limit")
            return json.loads(payload)
        except (OSError, ValueError, RecursionError):
            raise SourceError("source_unavailable") from None

    def token(self):
        if monotonic() < self._expires and access_token_seconds_left(self._token) > 20:
            return self._token
        try:
            secret = (self.secret / MS05_ANALYTICS_CLIENT).read_text(encoding="utf-8").strip()
        except OSError:
            raise SourceError("service_auth_unavailable") from None
        body = json.dumps({"client_id": MS05_ANALYTICS_CLIENT, "client_secret": secret}).encode()
        result = self._json(Request(self.auth + "/v1/auth/service-tokens", data=body,
                                    headers={"Content-Type": "application/json"}))
        try:
            token, ttl = result["access_token"], result["expires_in"]
            if type(ttl) is not int or not 0 < ttl <= 300 or result.get("token_type") != "Bearer":
                raise ValueError
            access_token_key_id(token)
        except (KeyError, TypeError, ValueError, InvalidAccessToken):
            raise SourceError("service_auth_unavailable") from None
        self._token, self._expires = token, monotonic() + max(0, ttl - 5)
        return token

    def pages(self, after_time: str, after_id: str):
        """Yield validated pages until MS01 has no later human or inference update."""
        for _ in range(MAX_PAGES):
            query = urlencode({"limit": PAGE, "after_time": after_time, "after_id": after_id})
            headers = {"Authorization": "Bearer " + self.token(), "Accept": "application/json"}
            data = self._json(Request(f"{self.inspections}/v1/analytics/records?{query}", headers=headers))
            try:
                records = [Fact.model_validate(item).model_dump() for item in data["records"]]
                after_time, after_id = data["next_after_time"], data["next_after_id"]
            except (ValidationError, KeyError, TypeError):
                raise SourceError("invalid_source_payload") from None
            if not records:
                return
            yield records, after_time, after_id

    def video_pages(self, origin: str, after_time: str, after_id: str, after_seq: int):
        """Yield validated pages of ONE origin. A page that carries an event of another origin is refused whole: the two streams are never mixed."""
        for _ in range(MAX_PAGES):
            query = urlencode({"limit": PAGE, "after_time": after_time, "after_id": after_id, "after_seq": after_seq, "origin": origin})
            headers = {"Authorization": "Bearer " + self.token(), "Accept": "application/json"}
            data = self._json(Request(f"{self.inspections}/v1/analytics/video-events?{query}", headers=headers))
            try:
                events = [VideoEvent.model_validate(item).model_dump() for item in data["events"]]
                after_time, after_id, after_seq = data["next_after_time"], data["next_after_id"], data["next_after_seq"]
            except (ValidationError, KeyError, TypeError):
                raise SourceError("invalid_source_payload") from None
            if any(item["origin"] != origin for item in events):
                raise SourceError("video_origin_mismatch")
            if not events:
                return
            yield events, (after_time, after_id, after_seq)
