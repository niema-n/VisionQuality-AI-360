"""Load checksum-pinned PatchCore models with bounded CPU residency."""

import hashlib
import io
import json
from collections import OrderedDict
from collections.abc import Callable
from pathlib import Path
from threading import Lock

import numpy as np
from models import DeepCandidate

from prepare_models import FROZEN_SHA256

from .domain import ModelSpec, Product, VisionError

MAX_WEIGHT_BYTES = 32 * 2**20
# This policy applies only to the immutable L07 diagnostic artifact.
FROZEN_DIAGNOSTIC = frozenset({"screw"})


def configure_cpu(threads: int) -> None:
    import torch

    torch.set_num_threads(threads)
    torch.set_num_interop_threads(1)
    torch.use_deterministic_algorithms(True)


def load_candidate(spec: ModelSpec, data: bytes):
    model = DeepCandidate(spec.algorithm, spec.parameters, Path("/tmp"))
    model.load(io.BytesIO(data))
    return model


def predict(model, spec: ModelSpec, pixels: np.ndarray) -> tuple[float, np.ndarray | None]:
    result = model.predict(pixels)
    score = float(result.pred_score.reshape(-1)[0])
    if not np.isfinite(score):
        raise ValueError("nonfinite image score")
    anomaly = result.anomaly_map
    spatial = None
    if anomaly is not None:
        spatial = np.array(anomaly.numpy().reshape(spec.size, spec.size), dtype=np.float32, copy=True)
        if not np.isfinite(spatial).all() or (spatial < 0).any():
            spatial = None
    return score, spatial


class ModelStore:
    def __init__(self, root: Path, capacity: int, loader: Callable = load_candidate) -> None:
        self._root, self._capacity, self._loader = root, capacity, loader
        self._lock = Lock()
        self._cache = OrderedDict()
        self._verified: set[Product] = set()
        self._specs: dict[Product, ModelSpec] = {}
        try:
            with (root / "frozen-l08.json").open("rb") as stream:
                manifest = stream.read(2**20)
            if hashlib.sha256(manifest).hexdigest() == FROZEN_SHA256:
                self._read_specs(json.loads(manifest))
        except OSError:
            return
        for spec in self._specs.values():
            try:
                self._checked_bytes(spec)
            except VisionError:
                continue
            self._verified.add(spec.product)

    def _read_specs(self, manifest: dict) -> None:
        size = manifest["configuration"]["size"]
        for run in manifest["runs"]:
            request = run["request"]
            if request["model"] == "patchcore":
                product = request["product"]
                self._specs[product] = ModelSpec(
                    product, run["artifact_sha256"]["model.pt"]["sha256"], run["run_id"],
                    run["release"]["versions"]["gold"], run["threshold"], run["pixel_threshold"],
                    size, request["hyperparameters"], diagnostic_only=product in FROZEN_DIAGNOSTIC,
                )

    def _checked_bytes(self, spec: ModelSpec) -> bytes:
        path = self._root / f"{spec.product}.pt"
        try:
            if path.is_symlink() or not path.is_file():
                raise OSError
            with path.open("rb") as stream:
                data = stream.read(MAX_WEIGHT_BYTES + 1)
        except OSError:
            raise VisionError("model_unavailable", 503) from None
        if len(data) > MAX_WEIGHT_BYTES or hashlib.sha256(data).hexdigest() != spec.version:
            raise VisionError("model_unavailable", 503)
        return data

    @property
    def ready(self) -> bool:
        with self._lock:
            return bool(self._specs) and self._verified == set(self._specs)

    def catalogue(self) -> tuple[tuple[ModelSpec, bool], ...]:
        with self._lock:
            return tuple((spec, spec.product in self._verified) for spec in self._specs.values())

    def spec(self, category: str) -> ModelSpec:
        if category not in self._specs:
            if not self._specs:
                raise VisionError("model_unavailable", 503)
            raise VisionError("unknown_product", 404)
        return self._specs[category]

    def infer(self, spec: ModelSpec, pixels: np.ndarray) -> tuple[float, np.ndarray | None]:
        product = spec.product
        with self._lock:
            try:
                if product in self._cache:
                    self._cache.move_to_end(product)
                else:
                    data = self._checked_bytes(spec)
                    if len(self._cache) == self._capacity:
                        self._cache.popitem(last=False)
                    self._cache[product] = self._loader(spec, data)
                self._verified.add(product)
                return predict(self._cache[product], spec, pixels)
            except (OSError, RuntimeError, ValueError, TypeError, OverflowError):
                self._cache.pop(product, None)
                self._verified.discard(product)
                raise VisionError("model_unavailable", 503) from None
            except VisionError:
                self._verified.discard(product)
                raise
