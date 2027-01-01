"""Experimental model activation using MS04 decisions and the trusted L07 freeze."""

import hashlib
import json
import logging
import math
import re
from collections import OrderedDict
from dataclasses import dataclass, replace
from http.client import HTTPException
from pathlib import Path
from threading import Lock
from time import monotonic
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from vq360_jwt_contract import access_token_seconds_left

from prepare_models import FROZEN_SHA256

from .domain import ModelSpec, Product, VisionError
from .model_store import FROZEN_DIAGNOSTIC, MAX_WEIGHT_BYTES, ModelStore, load_candidate, predict

LOGGER = logging.getLogger("uvicorn.error")
ID = re.compile(r"[a-f0-9]{32}")
DIGEST = re.compile(r"[a-f0-9]{64}")
CODE = re.compile(r"[a-z0-9][a-z0-9_-]{0,39}")
LEASE_SECONDS = 30


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _origin(value):
    url = urlsplit(value or "")
    if (url.scheme not in {"http", "https"} or not url.hostname or url.path not in {"", "/"}
            or url.username is not None or url.query or url.fragment):
        raise ValueError("Invalid registry or issuer origin")
    return value.rstrip("/")


class RegistryClient:
    def __init__(self, origin: str, token_origin: str | None, secret: Path):
        self.origin, self.token_origin, self.secret = _origin(origin), _origin(token_origin), secret
        self.opener = build_opener(ProxyHandler({}), NoRedirect())
        self.token, self.expires = "", 0.0

    def _request(self, url, *, data=None, bearer=None, maximum=32 * 1024):
        headers = {}
        if data is not None:
            headers["Content-Type"] = "application/json"
        if bearer is not None:
            headers["Authorization"] = f"Bearer {bearer}"
        try:
            with self.opener.open(Request(url, data=data, headers=headers), timeout=4) as stream:
                body = stream.read(maximum + 1)
                if len(body) > maximum:
                    raise ValueError("registry response exceeds limit")
                return body, stream.headers
        except HTTPError as exc:
            with exc:
                if exc.code == 401 and bearer is not None:
                    raise VisionError("registry_token_rejected", 503) from None
                if exc.code == 404 and "/v1/resolution/" in url:
                    raise VisionError("unknown_product", 404) from None
            raise VisionError("registry_unavailable", 503) from None
        except (OSError, HTTPException, ValueError):
            raise VisionError("registry_unavailable", 503) from None

    def _access_token(self):
        if monotonic() < self.expires and access_token_seconds_left(self.token) > 20:
            return self.token
        try:
            secret = self.secret.read_text(encoding="utf-8").strip()
            body = json.dumps({"client_id": "svc-ms02-registry", "client_secret": secret}).encode()
            data, _ = self._request(self.token_origin + "/v1/auth/service-tokens", data=body)
            result = json.loads(data)
            if (result.get("token_type") != "Bearer" or type(result.get("expires_in")) is not int
                    or not 0 < result["expires_in"] <= 300 or not isinstance(result["access_token"], str)):
                raise ValueError
            self.token = result["access_token"]
            self.expires = monotonic() + max(0, result["expires_in"] - 3)
            return self.token
        except (OSError, KeyError, TypeError, ValueError, RecursionError):
            raise VisionError("registry_unavailable", 503) from None

    def _authorized_request(self, path, *, maximum=32 * 1024):
        try:
            return self._request(self.origin + path, bearer=self._access_token(), maximum=maximum)
        except VisionError as exc:
            if exc.code != "registry_token_rejected":
                raise
            self.token, self.expires = "", 0.0
            return self._request(self.origin + path, bearer=self._access_token(), maximum=maximum)

    def resolve(self, product):
        body, _ = self._authorized_request(f"/v1/resolution/experimental/{product}")
        try:
            result = json.loads(body)
            if (type(result["generation"]) is not int or result["generation"] < 0
                    or not isinstance(result["allowed"], list)
                    or any(not isinstance(item, str) or not ID.fullmatch(item) for item in result["allowed"])
                    or result["target"] is not None and not isinstance(result["target"], dict)):
                raise ValueError
            return result
        except (KeyError, TypeError, ValueError, RecursionError):
            raise VisionError("registry_unavailable", 503) from None

    def weight(self, spec):
        body, headers = self._authorized_request(f"/v1/models/{spec.l07_run_id}/weights", maximum=MAX_WEIGHT_BYTES)
        if (headers.get("X-Artifact-SHA256") != spec.version
                or headers.get("X-Model-Registry-Version") != str(spec.registry_version)
                or hashlib.sha256(body).hexdigest() != spec.version):
            raise VisionError("registry_artifact_invalid", 503)
        return body

    def products(self):
        body, _ = self._authorized_request("/v1/products", maximum=256 * 1024)
        try:
            records = json.loads(body)
            if not isinstance(records, list) or any(not CODE.fullmatch(row["code"]) for row in records):
                raise ValueError
            return records
        except (KeyError, TypeError, ValueError, RecursionError):
            raise VisionError("registry_unavailable", 503) from None


@dataclass
class Active:
    spec: ModelSpec
    model: object
    expires: float


class GovernedModels:
    def __init__(self, root: Path, registry: RegistryClient, loader=load_candidate, capacity=3):
        with (root / "frozen-l08.json").open("rb") as stream:
            raw = stream.read(2**20)
        if hashlib.sha256(raw).hexdigest() != FROZEN_SHA256:
            raise ValueError("Unrecognized L07 freeze")
        freeze = json.loads(raw)
        self._approved_specs = {}
        for row in freeze["runs"]:
            request = row["request"]
            if request["model"] in {"patchcore", "padim"} and request["product"] not in FROZEN_DIAGNOSTIC:
                spec = ModelSpec(request["product"], row["artifact_sha256"]["model.pt"]["sha256"],
                                 row["run_id"], row["release"]["versions"]["gold"], row["threshold"],
                                 row["pixel_threshold"], freeze["configuration"]["size"], request["hyperparameters"],
                                 algorithm=request["model"])
                self._approved_specs[spec.l07_run_id] = spec
        self._diagnostic = ModelStore(root, 1, loader)
        self._registry, self._loader = registry, loader
        self._lock = Lock()
        self._active: OrderedDict[Product, Active] = OrderedDict()
        self._capacity = capacity
        self._generations: dict[Product, int] = {}

    def _target(self, product, target, allowed):
        try:
            spec = self._approved_specs.get(target["id"])
            if spec is None:
                spec = self._custom_spec(product, target)
            name = f"vq360-{spec.product}-{spec.algorithm}"
            if (target["id"] not in allowed or spec.product != product or target["sha256"] != spec.version
                    or target["algorithm"] != spec.algorithm or target["name"] != name
                    or type(target["version"]) is not int or target["version"] <= 0):
                raise ValueError
        except (KeyError, TypeError, ValueError):
            raise VisionError("registry_target_invalid", 503) from None
        return replace(spec, registry_name=name, registry_version=target["version"])

    def _custom_spec(self, product, target):
        if any(spec.product == product for spec in self._approved_specs.values()):
            raise ValueError("Frozen products require their pinned specifications")
        settings = target["serving"]
        parameters = settings["parameters"]
        algorithm = target["algorithm"]
        if (not DIGEST.fullmatch(target["sha256"]) or not ID.fullmatch(target["id"])
                or not DIGEST.fullmatch(settings["dataset_version"]) or algorithm != "patchcore"
                or settings["size"] not in {128, 256} or parameters["backbone"] != "resnet18"
                or parameters["layers"] != ["layer2", "layer3"] or parameters["neighbors"] != 1
                or not 0 < parameters["coreset_sampling_ratio"] <= .1
                or not math.isfinite(settings["threshold"]) or not math.isfinite(settings["pixel_threshold"])):
            raise ValueError("Invalid dynamic serving specification")
        return ModelSpec(product, target["sha256"], target["id"], settings["dataset_version"], settings["threshold"],
                         settings["pixel_threshold"], settings["size"], parameters, algorithm=algorithm)

    def _snapshot(self, product):
        snapshot = self._registry.resolve(product)
        generation = snapshot["generation"]
        if generation < self._generations.get(product, 0):
            raise VisionError("registry_generation_replayed", 503)
        self._generations[product] = generation
        active = self._active.get(product)
        if active is not None and active.spec.l07_run_id not in snapshot["allowed"]:
            self._active.pop(product)
            LOGGER.info("MS02 registry removed authorization for %s %s", product, active.spec.l07_run_id)
        return snapshot

    def _resolve(self, product):
        try:
            snapshot = self._snapshot(product)
        except VisionError:
            active = self._active.get(product)
            if active is not None and monotonic() < active.expires:
                return active.spec
            raise
        target = snapshot["target"]
        if target is None:
            self._active.pop(product, None)
            raise VisionError("model_unavailable", 503)
        try:
            spec = self._target(product, target, snapshot["allowed"])
            active = self._active.get(product)
            if active is not None and spec == active.spec:
                active.expires = monotonic() + LEASE_SECONDS
                self._active.move_to_end(product)
                return active.spec
            model = self._loader(spec, self._registry.weight(spec))
            live = self._snapshot(product)
            if live != snapshot:
                raise VisionError("registry_changed_during_activation", 503)
            self._active[product] = Active(spec, model, monotonic() + LEASE_SECONDS)
            self._active.move_to_end(product)
            if len(self._active) > self._capacity:
                self._active.popitem(last=False)
            LOGGER.info("MS02 registry activated %s %s version %s generation %s",
                        product, spec.l07_run_id, spec.registry_version, live["generation"])
            return spec
        except (VisionError, OSError, RuntimeError, ValueError, TypeError) as exc:
            LOGGER.warning("MS02 registry activation refused for %s generation %s", product, snapshot["generation"])
            remaining = self._active.get(product)
            if remaining is not None and monotonic() < remaining.expires:
                return remaining.spec
            raise VisionError("model_unavailable", 503) from exc

    def spec(self, category: str) -> ModelSpec:
        product = category
        if not CODE.fullmatch(product) or product in {"auto", "unknown"}:
            raise VisionError("unknown_product", 404)
        if product in FROZEN_DIAGNOSTIC:
            return self._diagnostic.spec(category)
        with self._lock:
            return self._resolve(product)

    @property
    def ready(self):
        try:
            for product in sorted({spec.product for spec in self._approved_specs.values()}):
                self.spec(product)
        except VisionError:
            return False
        return FROZEN_DIAGNOSTIC <= {spec.product for spec, available in self._diagnostic.catalogue() if available}

    def catalogue(self):
        result = [(spec, available) for spec, available in self._diagnostic.catalogue()
                  if spec.diagnostic_only]
        for product in (entry["code"] for entry in self._registry.products() if entry["mode"] == "experimental"):
            try:
                result.append((self.spec(product), True))
            except VisionError:
                continue
        return tuple(result)

    def recognition_catalogue(self):
        with self._lock:
            return self._registry.products()

    def infer(self, spec, pixels):
        if spec.diagnostic_only:
            return self._diagnostic.infer(spec, pixels)
        with self._lock:
            active = self._active.get(spec.product)
            if active is None or active.spec != spec or monotonic() >= active.expires:
                raise VisionError("model_changed_retry", 503)
            try:
                return predict(active.model, spec, pixels)
            except (RuntimeError, ValueError, TypeError):
                self._active.pop(spec.product, None)
                raise VisionError("model_unavailable", 503) from None
