# ruff: noqa: E501
"""Idempotence and recovery of the MS04 MLflow publisher, against an in-memory fake of the tracking client."""

import hashlib
import importlib.util
import json
import sys
import types
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "docker" / "migration" / "publish_l15ter_mlflow.py"


class FakeTracking:
    """Just enough of the REST client: experiments, runs, tags, search by tag, delete, uploads, a registry."""

    runs: dict = {}
    registry: list = []
    counter = 0

    def __init__(self, origin):
        self.uploads = []

    def experiment(self, name):
        return "7"

    def create(self, experiment, name, tags):
        FakeTracking.counter += 1
        run_id = f"run{FakeTracking.counter}"
        info = {"run_id": run_id, "status": "RUNNING", "artifact_uri": f"mlflow-artifacts:/7/{run_id}/artifacts"}
        FakeTracking.runs[run_id] = {"info": info, "tags": dict(tags), "params": {}, "metrics": {}, "files": [], "deleted": False}
        return info

    def log(self, run_id, params, metrics):
        FakeTracking.runs[run_id]["params"].update(params)
        FakeTracking.runs[run_id]["metrics"].update(metrics)

    def upload(self, info, path):
        FakeTracking.runs[info["run_id"]]["files"].append(path.name)

    def status(self, run_id, status):
        FakeTracking.runs[run_id]["info"]["status"] = status

    def get(self, run_id):
        run = FakeTracking.runs[run_id]
        return {"info": run["info"], "data": {"tags": [{"key": k, "value": v} for k, v in run["tags"].items()],
                                              "metrics": list(run["metrics"]), "params": list(run["params"])}}

    def call(self, resource, data=None, *, query=None):
        if resource == "registered-models/search":
            return {"registered_models": FakeTracking.registry}
        if resource == "runs/search":
            key = data["filter"].split("'")[1]
            found = [self.get(r) for r, v in FakeTracking.runs.items() if v["tags"].get("l15ter_key") == key and not v["deleted"]]
            return {"runs": found}
        if resource == "runs/delete":
            FakeTracking.runs[data["run_id"]]["deleted"] = True
            return {}
        if resource == "runs/set-tag":
            FakeTracking.runs[data["run_id"]]["tags"][data["key"]] = data["value"]
            return {}
        raise AssertionError(resource)


@pytest.fixture
def publisher(tmp_path, monkeypatch):
    FakeTracking.runs, FakeTracking.registry, FakeTracking.counter = {}, [{"name": "existing-model"}], 0
    module = types.ModuleType("tracking")
    module.Tracking = FakeTracking
    monkeypatch.setitem(sys.modules, "tracking", module)
    export = tmp_path / "export"
    (export / "artifacts").mkdir(parents=True)
    artifact = export / "artifacts" / "fit__selection_lock.json"
    artifact.write_text("{}", encoding="utf-8")
    payload = {"experiment": "l15ter-predictive-quality", "protocol_sha256": "p" * 64, "runs": {
        "fit": {"key": "k" * 64, "source_run_id": "local1", "run_name": "fit-and-selection", "tags": {"stage": "exploratory"},
                "params": {"seed": "42"}, "metrics": {"val/B0/pr_auc": 0.14, "bad": float("nan"), "val/B1/pr_auc": 0.47},
                "artifacts": [{"name": artifact.name, "sha256": hashlib.sha256(artifact.read_bytes()).hexdigest()}]}}}
    (export / "payload.json").write_text(json.dumps(payload), encoding="utf-8")
    spec = importlib.util.spec_from_file_location("publish_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "EXPORT", export)
    return module


def test_publish_is_idempotent_non_promotable_and_leaves_the_registry_alone(publisher):
    first = publisher.publish()
    entry = first["runs"]["fit"]
    assert entry["action"] == "created" and entry["metrics"] == 2 and entry["stored"]["state"] == "complete"
    assert entry["stored"]["promotable"] == "false" and entry["artifacts"] == ["fit__selection_lock.json"]
    again = publisher.publish()
    assert again["runs"]["fit"]["action"] == "existing" and again["runs"]["fit"]["run_id"] == entry["run_id"]
    assert len([r for r in FakeTracking.runs.values() if not r["deleted"]]) == 1
    assert first["model_registry"] == {"before": 1, "after": 1, "unchanged": True}
    assert again["model_registry"]["unchanged"] is True


def test_an_interrupted_upload_is_deleted_and_redone(publisher):
    first = publisher.publish()["runs"]["fit"]["run_id"]
    FakeTracking.runs[first]["tags"]["l15ter_state"] = "uploading"
    redone = publisher.publish()["runs"]["fit"]
    assert redone["action"] == "created" and redone["run_id"] != first
    assert FakeTracking.runs[first]["deleted"] is True
    assert len([r for r in FakeTracking.runs.values() if not r["deleted"]]) == 1


def test_a_corrupted_artifact_stops_the_publication(publisher, tmp_path):
    (tmp_path / "export" / "artifacts" / "fit__selection_lock.json").write_text("tampered", encoding="utf-8")
    with pytest.raises(SystemExit, match="digest mismatch"):
        publisher.publish()
