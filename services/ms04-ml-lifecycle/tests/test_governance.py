"""Test governance state, split duties, failure recovery and optimistic concurrency."""

import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from ms04_registry.store import Governance, GovernanceError  # noqa: E402


def record(model_id, algorithm):
    return {"l07_run_id": model_id, "name": f"vq360-bottle-{algorithm}", "product": "bottle",
            "algorithm": algorithm, "model_sha256": "a" * 64, "candidate": algorithm == "patchcore"}


def permit():
    return None


@pytest.fixture
def store(tmp_path):
    db = Governance(tmp_path / "governance.db", qualification=True)
    db.ingest(record("a" * 32, "patchcore"), lambda _: 1)
    db.ingest(record("b" * 32, "padim"), lambda _: 1)
    return db


def test_import_retry_after_remote_create_and_local_failure(tmp_path):
    db = Governance(tmp_path / "registry.db")
    model = record("a" * 32, "patchcore")
    remote = {}

    def interrupted(entry):
        remote[entry["l07_run_id"]] = 1
        raise GovernanceError("registry_unavailable", 503)

    with pytest.raises(GovernanceError, match="registry_unavailable"):
        db.ingest(model, interrupted)
    assert db.list() == []
    for _ in range(2):
        assert db.ingest(model, lambda row: remote[row["l07_run_id"]]) == 1
    assert len(db.list()) == 1
    assert [event["action"] for event in db.events(model["l07_run_id"])] == ["REGISTERED", "EVALUATED", "CANDIDATE"]


def test_production_duties_and_authority_refuse_changes(store):
    target = "a" * 32

    def unavailable():
        raise GovernanceError("session_authority_unavailable", 503)

    with pytest.raises(GovernanceError, match="independent_confirmation_required"):
        store.approve(target, "production", "quality", "request confirmation", permit)
    with pytest.raises(GovernanceError, match="session_authority_unavailable"):
        store.approve(target, "experimental", "quality", "request approval", unavailable)
    assert store.version(target)["status"] == "CANDIDATE"
    store.approve(target, "experimental", "quality", "approved for study", permit)
    with pytest.raises(GovernanceError, match="separation_of_duties"):
        store.select(target, "bottle", "experimental", 0, "quality", "denied", permit, lambda _: None)
    assert store.resolve("bottle", "experimental")["target"] is None


def test_racing_deployment_and_rollback_cannot_reactivate_retired_model(store):
    first, second = "a" * 32, "b" * 32
    for item in (first, second):
        store.approve(item, "experimental", "quality", "approved for study", permit)
    store.select(first, "bottle", "experimental", 0, "admin", "first version", permit, lambda _: None)
    barrier = Barrier(2)

    def change():
        try:
            result = store.select(second, "bottle", "experimental", 1, "admin", "second version", permit,
                                  lambda _: barrier.wait(timeout=3))
            return result["generation"]
        except GovernanceError as exc:
            return exc.code

    with ThreadPoolExecutor(2) as executor:
        assert sorted(map(str, executor.map(lambda _: change(), range(2)))) == ["2", "generation_conflict"]
    assert store.select(first, "bottle", "experimental", 2, "admin", "rollback",
                        permit, lambda _: None, rollback=True)["kind"] == "rollback"
    store.retire(second, "quality", "withdrawn fixture", permit)
    with pytest.raises(GovernanceError, match="model_not_eligible"):
        store.select(second, "bottle", "experimental", 3, "admin", "retired rollback",
                     permit, lambda _: None, rollback=True)
    assert store.resolve("bottle", "experimental")["allowed"] == [first]
