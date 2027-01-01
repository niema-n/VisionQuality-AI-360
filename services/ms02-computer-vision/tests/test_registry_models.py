"""Verify exact weight identity and safe runtime activation and fallback."""

import hashlib
import json
import sys
from pathlib import Path

import pytest

root = Path(__file__).resolve().parents[1]
sys.path.extend([str(root), str(root / "src"), str(root / "benchmark")])
from ms02_vision import registry_models  # noqa: E402
from ms02_vision.domain import ModelSpec, VisionError  # noqa: E402


def test_declared_checksum_cannot_authorize_corrupt_download(monkeypatch, tmp_path):
    checked = hashlib.sha256(b"trusted").hexdigest()
    spec = ModelSpec("bottle", checked, "a" * 32, "gold", 1, 2, 256, {}, registry_version=1)
    client = registry_models.RegistryClient("http://localhost", "http://localhost", tmp_path / "secret")
    monkeypatch.setattr(client, "_access_token", lambda: "ephemeral-fixture")
    monkeypatch.setattr(client, "_request", lambda *_a, **_k: (
        b"damaged", {"X-Artifact-SHA256": checked, "X-Model-Registry-Version": "1"},
    ))
    with pytest.raises(VisionError, match="registry_artifact_invalid"):
        client.weight(spec)


def test_invalid_activation_keeps_only_currently_authorized_model(tmp_path, monkeypatch):
    rows, targets = [], {}
    for algorithm, model_id in (("patchcore", "a" * 32), ("padim", "b" * 32)):
        digest = hashlib.sha256(model_id.encode()).hexdigest()
        rows.append({"request": {"product": "bottle", "model": algorithm, "hyperparameters": {}},
                     "run_id": model_id, "release": {"versions": {"gold": "gold"}},
                     "threshold": 1, "pixel_threshold": 2, "artifact_sha256": {"model.pt": {"sha256": digest}}})
        targets[algorithm] = {"id": model_id, "sha256": digest, "algorithm": algorithm,
                              "name": f"vq360-bottle-{algorithm}", "version": 1}
    raw = json.dumps({"runs": rows, "configuration": {"size": 256}}).encode()
    (tmp_path / "frozen-l08.json").write_bytes(raw)
    monkeypatch.setattr(registry_models, "FROZEN_SHA256", hashlib.sha256(raw).hexdigest())

    class RegistryFixture:
        def __init__(self):
            self.snapshot = {"generation": 1, "target": targets["patchcore"], "allowed": ["a" * 32]}

        def resolve(self, _product):
            return self.snapshot

        def weight(self, spec):
            if spec.algorithm == "padim":
                raise VisionError("registry_artifact_invalid", 503)
            return spec.l07_run_id.encode()

    registry = RegistryFixture()
    models = registry_models.GovernedModels(tmp_path, registry, loader=lambda _spec, data: data)
    assert models.spec("bottle").algorithm == "patchcore"
    registry.snapshot = {"generation": 2, "target": targets["padim"], "allowed": ["a" * 32, "b" * 32]}
    assert models.spec("bottle").algorithm == "patchcore"
    registry.snapshot = {"generation": 3, "target": targets["padim"], "allowed": ["b" * 32]}
    with pytest.raises(VisionError, match="model_unavailable"):
        models.spec("bottle")


def test_rejected_service_token_is_renewed_once_after_auth_restart(monkeypatch, tmp_path):
    client = registry_models.RegistryClient("http://localhost", "http://localhost", tmp_path / "secret")
    issuances = []
    client.token, client.expires = "stale", float("inf")

    def token():
        if not client.token:
            issuances.append(True)
            client.token = "fresh"
        return client.token

    def request(_url, *, bearer, maximum):
        if bearer == "stale":
            raise VisionError("registry_token_rejected", 503)
        return b'{"generation":1,"target":null,"allowed":[]}', {}

    monkeypatch.setattr(client, "_access_token", token)
    monkeypatch.setattr(client, "_request", request)
    assert client.resolve("bottle")["generation"] == 1
    assert len(issuances) == 1
