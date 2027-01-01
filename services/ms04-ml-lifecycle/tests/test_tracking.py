"""Focused tests for private artifact routing and checkpoint reuse."""

import hashlib
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common import canonical_json, sha256, write_json  # noqa: E402

import benchmark  # noqa: E402
from tracking import Tracking  # noqa: E402


@pytest.mark.parametrize("uri", ("file:///data", "mlflow-artifacts://external/x", "mlflow-artifacts:/../x"))
def test_reject_external_or_escaping_artifact_store(uri):
    with pytest.raises(ValueError, match="artifact URI"):
        Tracking("http://127.0.0.1:5504").artifact_url({"artifact_uri": uri}, "model.pt")


def test_local_artifact_route():
    tracker = Tracking("http://127.0.0.1:5504")
    assert tracker.artifact_url({"artifact_uri": "mlflow-artifacts:/2/run/artifacts"}, "model.pt").endswith(
        "/api/2.0/mlflow-artifacts/artifacts/2/run/artifacts/model.pt",
    )


def test_finished_attempt_is_reused_after_commit(tmp_path):
    original = {"product": "bottle", "model": "baseline", "git_commit": "base",
                "source_fingerprint": "code", "smoke": False, "seed": 42}
    identity = {field: value for field, value in original.items() if field != "git_commit"}
    key = hashlib.sha256(canonical_json(identity)).hexdigest()
    job = tmp_path / "runs/bottle/baseline" / key
    attempt = job / "test-run"
    attempt.mkdir(parents=True)
    artifact = attempt / "model.joblib"
    artifact.write_bytes(b"trusted fixture")
    write_json(job / "current.json", {"run_id": "test-run"})
    write_json(attempt / "request.json", original)
    write_json(attempt / "result.json", {"metrics": {"threshold": 0.1}})
    write_json(attempt / "checksums.json", {
        "model.joblib": {"sha256": sha256(artifact), "size": artifact.stat().st_size},
    })
    tracking = SimpleNamespace(get=lambda _: {"info": {"run_id": "test-run", "status": "FINISHED"}})
    report = benchmark.record_run(
        tracking, "experiment", {**original, "git_commit": "later commit"}, None, None, None, {}, "image", tmp_path,
    )
    assert report["run_id"] == "test-run" and report["request"] == original
    artifact.write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="artifact differs"):
        benchmark.record_run(tracking, "experiment", original, None, None, None, {}, "image", tmp_path)
