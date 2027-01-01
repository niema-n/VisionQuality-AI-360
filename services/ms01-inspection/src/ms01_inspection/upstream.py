# ruff: noqa: E501
"""Use audience-specific MS07 service tokens for MS02 and MS04."""

import base64
import json
import logging
from pathlib import Path
from threading import Lock
from time import monotonic
from typing import Annotated, Literal
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from pydantic import BaseModel, Field, FiniteFloat, ValidationError
from vq360_jwt_contract import InvalidAccessToken, access_token_key_id, access_token_seconds_left

from .domain import Product, WorkflowError
from .images import inspect_image

LOGGER = logging.getLogger("ms01.upstream")

Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
RunID = Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]


class Analysis(BaseModel):
    product: Product
    model: Literal["patchcore", "padim"]
    model_version: Digest
    l07_run_id: RunID
    gold_version: Digest
    registry_name: str | None
    registry_version: int | None
    image_threshold: FiniteFloat
    pixel_threshold: FiniteFloat | None
    qualification: Literal["experimental_candidate", "predictive_no_go"]
    raw_score: FiniteFloat
    above_threshold: bool
    decision: Literal["experimental_anomaly", "experimental_no_anomaly", "human_review_required"]
    width: int
    height: int
    inference_ms: FiniteFloat
    localization: Literal["available", "unavailable"]
    segmentation: Literal["experimental", "not_qualified"]
    geometry: dict | None
    defect_type: str
    business_severity: Literal["undetermined"]
    heatmap_png_base64: str | None = None


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _error_code(error):
    """The short `code` field of an upstream JSON error body, if there is one (diagnostic only)."""
    try:
        return str(json.loads(error.read(2048)).get("code"))[:60]
    except (AttributeError, OSError, ValueError):
        return None


def origin(value):
    parsed = urlsplit(value)
    if (parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.path not in {"", "/"}
            or parsed.username is not None or parsed.query or parsed.fragment):
        raise ValueError("Invalid upstream origin")
    return value.rstrip("/")


class WorkflowClients:
    def __init__(self, auth, vision, registry, secret_directory: Path):
        self.auth, self.vision, self.registry = map(origin, (auth, vision, registry))
        self.secrets = secret_directory
        self._tokens = {}
        self._lock = Lock()
        self._opener = build_opener(ProxyHandler({}), NoRedirect())

    def _request(self, target, data=None, media=None, bearer=None, *, maximum=256 * 1024, not_found=None):
        headers = {"Accept": "application/json"}
        if media is not None:
            headers["Content-Type"] = media
        if bearer is not None:
            headers["Authorization"] = "Bearer " + bearer
        started = monotonic()
        try:
            with self._opener.open(Request(target, data=data, headers=headers), timeout=10) as response:
                payload = response.read(maximum + 1)
            if len(payload) > maximum:
                raise ValueError("Upstream response limit")
            return json.loads(payload)
        except (OSError, ValueError, RecursionError) as error:
            if not_found is not None and getattr(error, "code", None) == 404:
                raise WorkflowError(not_found, 404) from None
            # Diagnostic only: which upstream path, which failure class, how long (no URL query, no body, no token).
            LOGGER.warning(
                "upstream failure path=%s kind=%s http=%s code=%s elapsed_ms=%d",
                urlsplit(target).path,
                type(error).__name__,
                getattr(error, "code", None),
                _error_code(error),
                1000 * (monotonic() - started),
            )
            raise WorkflowError("upstream_unavailable", 503) from None

    def _token(self, client):
        with self._lock:
            token, expires = self._tokens.get(client, ("", 0))
            if monotonic() < expires and access_token_seconds_left(token) > 20:
                return token
            try:
                secret = (self.secrets / client).read_text(encoding="utf-8").strip()
                data = json.dumps({"client_id": client, "client_secret": secret}).encode()
                result = self._request(self.auth + "/v1/auth/service-tokens", data, "application/json")
                token, ttl = result["access_token"], result["expires_in"]
                if type(ttl) is not int or not 0 < ttl <= 300 or result.get("token_type") != "Bearer":
                    raise ValueError
                access_token_key_id(token)
            except (OSError, ValueError, KeyError, TypeError, InvalidAccessToken):
                raise WorkflowError("service_auth_unavailable", 503) from None
            self._tokens[client] = token, monotonic() + max(0, ttl - 5)
            return token

    def video_session(self, session_id):
        """The closed record of a tracking session, read from MS02 with MS01's own service identity (never from the client)."""
        return self._request(f"{self.vision}/v1/video-sessions/{session_id}", bearer=self._token("svc-ms01-vision"), maximum=2 * 1024 * 1024, not_found="video_session_not_found")

    def video_sessions_of(self, owner):
        """Summaries of the closed sessions MS02 holds for ONE owner (MS01 passes the caller's own subject, never a client-supplied one)."""
        data = self._request(f"{self.vision}/v1/video-sessions?owner={owner}", bearer=self._token("svc-ms01-vision"), maximum=512 * 1024)
        if not isinstance(data, list):
            raise WorkflowError("upstream_unavailable", 503)
        return data

    def inspect(self, product, data, info):
        response = self._request(f"{self.vision}/v1/products/{product}/analyses?visuals=false&heatmap_only=true",
                                 data, "image/png", self._token("svc-ms01-vision"), maximum=12 * 1024 * 1024)
        try:
            analysis = Analysis.model_validate(response)
            if (analysis.product, analysis.width, analysis.height) != (product, info.width, info.height):
                raise ValueError
            above = analysis.raw_score > analysis.image_threshold
            if analysis.above_threshold != above:
                raise ValueError
            decision = "experimental_anomaly" if above else "experimental_no_anomaly"
            diagnostic = analysis.qualification == "predictive_no_go"
            if diagnostic:
                decision = "human_review_required"
            if analysis.decision != decision:
                raise ValueError
            if analysis.heatmap_png_base64 is not None:
                heatmap = base64.b64decode(analysis.heatmap_png_base64, validate=True)
                dimensions = inspect_image(heatmap)
                if (dimensions.width, dimensions.height) != (info.width, info.height):
                    raise ValueError
            elif analysis.localization == "available":
                raise ValueError
        except (ValidationError, ValueError, WorkflowError):
            raise WorkflowError("invalid_inference_provenance", 503) from None
        token = self._token("svc-ms01-models")
        model = self._request(f"{self.registry}/v1/models/{analysis.l07_run_id}", bearer=token)
        try:
            trace = model["evidence"]
            if ((model["product"], model["algorithm"], model["sha256"], trace["gold_version"],
                 trace["threshold"], trace["pixel_threshold"]) !=
                    (product, analysis.model, analysis.model_version, analysis.gold_version,
                     analysis.image_threshold, analysis.pixel_threshold) or model["status"] == "RETIRED"):
                raise ValueError
            generation = None
            if not diagnostic:
                resolution = self._request(f"{self.registry}/v1/resolution/experimental/{product}", bearer=token)
                target = resolution["target"]
                expected = {"id": analysis.l07_run_id, "sha256": analysis.model_version, "name": analysis.registry_name,
                            "version": analysis.registry_version, "algorithm": analysis.model}
                if any(target.get(key) != value for key, value in expected.items()) or model["status"] != "DEPLOYED":
                    raise ValueError
                generation = resolution["generation"]
            elif (analysis.model != "patchcore" or analysis.registry_version is not None
                  or trace["scientific_qualification"] != "diagnostic_only"):
                raise ValueError
            return {**analysis.model_dump(), "registry_name": model["name"], "registry_version": model["version"],
                    "resolution_generation": generation, "l08_run_id": trace["l08_run_id"],
                    "gold_dvc": trace["gold_dvc"], "mode": "diagnostic" if diagnostic else "experimental"}
        except (AttributeError, KeyError, TypeError, ValueError):
            raise WorkflowError("invalid_inference_provenance", 503) from None
