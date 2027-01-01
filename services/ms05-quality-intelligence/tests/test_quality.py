"""Cover KPIs, synthetic drift, predictive degradation, alert persistence and RBAC."""

import random
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from vq360_jwt_contract import InvalidAccessToken, PrincipalType
from vq360_jwt_contract.authority import AuthorityError

from ms05_quality import cycle, drift, kpi, performance
from ms05_quality.api import create_app
from ms05_quality.settings import Settings
from ms05_quality.source import SourceError
from ms05_quality.store import Conflict, Store

START = datetime.now(UTC) - timedelta(hours=12)
MANAGER = UUID("1a828e28-f803-43cd-b37c-b1cd194bd1a0")


def row(index, *, brightness=100.0, score=1.0, flagged=False, verdict=None, product="bottle", source="operational",
        model="a" * 64, rng=None):
    rng = rng or random.Random(index)
    created = (START + timedelta(minutes=index)).isoformat()
    return {
        "id": str(uuid4()), "product": product, "source": source, "created_at": created, "updated_at": created,
        "revision": 0 if verdict is None else 1, "verdict": verdict,
        "defect_type": "scratch" if verdict == "defect" else None,
        "reviewed_at": (START + timedelta(minutes=index, hours=1)).isoformat() if verdict else None,
        "model": "patchcore", "model_version": model, "registry_version": 1, "qualification": "experimental_candidate",
        "decision": "human_review_required" if product == "screw" else ("experimental_anomaly" if flagged
                                                                       else "experimental_no_anomaly"),
        "above_threshold": flagged, "raw_score": score + rng.gauss(0, .05), "image_threshold": 2.0,
        "inference_ms": 400 + rng.random() * 50, "width": 96, "height": 72,
        "brightness": brightness + rng.gauss(0, 4), "contrast": 20 + rng.gauss(0, 2),
        "red": int(brightness + rng.gauss(0, 3)), "green": int(brightness + rng.gauss(0, 3)),
        "blue": int(brightness + rng.gauss(0, 3)),
    }


def population(count, offset=0, **changes):
    return [row(offset + index, **changes) for index in range(count)]


@pytest.fixture
def settings(tmp_path):
    return Settings(database=tmp_path / "quality.db", drift_minimum=30, performance_window=30,
                    performance_minimum=20, backlog_limit=1000)


@pytest.fixture
def store(settings):
    return Store(settings.database)


def load(store, rows):
    store.upsert_records(rows, rows[-1]["updated_at"], rows[-1]["id"])


def test_kpis_use_reviewed_sample_and_never_report_screw_yield():
    rows = [row(index, flagged=index % 4 == 0, verdict="defect" if index % 8 == 0 else
              ("normal" if index % 4 == 0 else None)) for index in range(40)]
    result = kpi.compute(rows, "bottle", (START + timedelta(days=1)).isoformat(), 168)
    assert result["inspections"] == 40 and result["model_flagged_rate"]["count"] == 10
    assert result["first_pass_yield"]["value"] == 0.75
    assert result["human_defect_rate"]["total"] == 10 and result["human_defect_rate"]["count"] == 5
    assert result["defects_per_million_reviewed"] == 500_000
    assert result["pending_review"] == 30 and result["defect_pareto"] == [{"defect_type": "scratch", "count": 5}]
    low, high = result["human_defect_rate"]["ci95"]
    assert low < 0.5 < high and result["median_review_latency_hours"] == pytest.approx(1)
    screw = kpi.compute([row(index, product="screw") for index in range(5)], "screw", START.isoformat(), 168)
    assert screw["first_pass_yield"] is None and screw["human_review_required_rate"]["value"] == 1


def test_synthetic_visual_shift_is_drift_but_stable_data_is_not():
    reference = population(60, brightness=80)
    stable = population(60, offset=100, brightness=80)
    shifted = population(60, offset=200, brightness=180)
    options = {"minimum": 30, "drift_share": 0.5, "threshold": 0.05}
    assert drift.analyse(reference, stable, **options)["families"]["visual"]["dataset_drift"] is False
    result = drift.analyse(reference, shifted, **options)
    visual = result["families"]["visual"]
    assert visual["dataset_drift"] and visual["columns"]["brightness"]["p_value"] < 1e-6
    assert result["families"]["score"]["dataset_drift"] is False
    assert "does not measure prediction quality" in result["interpretation"]
    assert drift.analyse(reference[:10], shifted, **options)["status"] == "insufficient_data"


def test_score_and_decision_drift_are_separate_from_visual_drift():
    reference = population(60, score=1.0)
    current = population(60, offset=100, score=2.6, flagged=True)
    result = drift.analyse(reference, current, minimum=30, drift_share=0.5, threshold=0.05,)
    assert result["families"]["score"]["dataset_drift"] and result["families"]["decision"]["dataset_drift"]
    assert result["families"]["visual"]["dataset_drift"] is False


def test_model_change_is_reported_with_drift():
    result = drift.analyse(population(40, score=1.0), population(40, offset=100, score=2.5, model="c" * 64),
                           minimum=30, drift_share=0.5, threshold=0.05)
    assert result["model_changed"] is True


def labelled(count, offset, agree, product="bottle"):
    items = []
    for index in range(count):
        flagged = index % 2 == 0
        truth = flagged if agree else not flagged
        items.append(row(offset + index, flagged=flagged, verdict="defect" if truth else "normal", product=product))
    return items


def test_prediction_degradation_requires_human_verdicts_not_distribution_change():
    options = {"window": 30, "minimum": 20, "floor": 0.8}
    steady = performance.analyse(labelled(30, 0, True) + labelled(30, 100, True), "bottle", **options)
    assert steady["status"] == "ok" and steady["degraded"] is False
    assert steady["current"]["accuracy"]["value"] == 1
    worse = performance.analyse(labelled(30, 0, True) + labelled(30, 100, False), "bottle", **options)
    assert worse["degraded"] and set(worse["reasons"]) == {
        "accuracy_confidence_below_floor", "accuracy_dropped_versus_reference"}
    assert worse["current"]["fp"] + worse["current"]["fn"] == 30
    assert performance.analyse(labelled(10, 0, False), "bottle", **options)["status"] == "insufficient_data"
    shifted_but_correct = labelled(30, 0, True)
    assert performance.analyse(shifted_but_correct, "bottle", **options)["degraded"] is False
    assert performance.analyse(labelled(30, 0, False, product="screw"), "screw", **options)["diagnostic_only"] is True


class Source:
    def __init__(self, rows=(), fail=False):
        self.rows, self.fail = list(rows), fail

    def pages(self, after_time, after_id):
        if self.fail:
            raise SourceError("source_unavailable")
        fresh = [item for item in self.rows if (item["updated_at"], item["id"]) > (after_time, after_id)]
        if fresh:
            yield fresh, fresh[-1]["updated_at"], fresh[-1]["id"]


def run_cycle(settings, store, source):
    run = store.enqueue_run("manual", str(MANAGER))
    store.claim_run()
    try:
        cycle.sync(settings, store, source)
    except SourceError:
        pass
    summary = {"kpi": cycle.compute_kpis(settings, store, run["id"]),
               "drift": cycle.compute_drift(settings, store, run["id"]),
               "performance": cycle.compute_performance(settings, store, run["id"]),
               "alerts": cycle.evaluate_alerts(settings, store, run["id"])}
    store.finish_run(run["id"], "succeeded", summary)
    return summary


def test_drift_and_degradation_raise_distinct_persistent_alerts(settings, store):
    baseline_rows = population(40, brightness=80)
    source = Source(baseline_rows)
    run_cycle(settings, store, source)
    assert store.alerts(None, None, 10) == []
    store.create_baseline("bottle", "operational", 40, "", 30, str(MANAGER), None)
    source.rows += population(40, offset=100, brightness=180)
    first = run_cycle(settings, store, source)
    kinds = {alert["kind"] for alert in store.alerts("open", None, 10)}
    assert kinds == {"data_drift"} and first["alerts"]["opened"] >= 1
    key = store.alerts("open", None, 1)[0]
    run_cycle(settings, store, source)
    again = store.alerts("open", None, 10)
    assert len({item["dedup_key"] for item in again}) == len(again)
    assert next(item for item in again if item["id"] == key["id"])["occurrences"] == 2
    assert all(item["automatic_action"] == "none" for item in again)
    acknowledged = store.acknowledge(key["id"], str(MANAGER), "Investigating lighting change")
    assert acknowledged["status"] == "acknowledged" and acknowledged["acknowledged_by"] == str(MANAGER)
    with pytest.raises(Conflict):
        store.acknowledge(key["id"], str(MANAGER), "Second acknowledgement")
    source.rows += labelled(60, 300, False)
    run_cycle(settings, store, source)
    assert "predictive_degradation" in {item["kind"] for item in store.alerts("open", None, 20)}
    restarted = Store(settings.database)
    assert {item["id"] for item in restarted.alerts(None, None, 20)} >= {key["id"]}


def test_alert_resolves_when_condition_clears_and_source_failure_keeps_cached_reports(settings, store):
    settings = settings.model_copy(update={"backlog_limit": 5})
    rows = population(10, brightness=100)
    source = Source(rows)
    run_cycle(settings, store, source)
    assert {item["kind"] for item in store.alerts("open", None, 10)} == {"review_backlog"}
    later = (START + timedelta(days=2)).isoformat()
    for item in rows:
        item.update(verdict="normal", reviewed_at=item["created_at"], updated_at=later)
    source.rows = rows
    run_cycle(settings, store, Source(rows))
    assert store.alerts("open", None, 10) == [] and store.alerts("resolved", None, 10)
    run_cycle(settings, store, Source(fail=True))
    outage = store.alerts("open", None, 10)
    assert [item["kind"] for item in outage] == ["source_unavailable"]
    assert store.sync_state()["last_error"] == "source_unavailable" and store.scopes() == [("bottle", "operational")]
    assert store.reports("kpi", None, None, 1)
    run_cycle(settings, store, Source(rows))
    assert store.alerts("open", None, 10) == []


def test_run_queue_is_exclusive_and_baseline_needs_enough_records(settings, store):
    first = store.enqueue_run("manual", str(MANAGER))
    with pytest.raises(Conflict):
        store.enqueue_run("scheduled", None)
    assert store.claim_run() == first["id"] and store.claim_run() is None
    store.finish_run(first["id"], "failed", error="ConnectError")
    assert store.enqueue_run("manual", str(MANAGER))["status"] == "queued"
    with pytest.raises(Conflict):
        store.create_baseline("bottle", "operational", 50, "", 30, str(MANAGER), None)


class Tokens:
    def verify(self, value):
        rights = {
            "reader": (PrincipalType.USER, {"quality:read"}),
            "manager": (PrincipalType.USER, {"quality:read", "quality:manage"}),
            "machine": (PrincipalType.SERVICE, {"quality:read", "quality:manage"}),
        }
        if value not in rights:
            raise InvalidAccessToken()
        kind, permissions = rights[value]
        return SimpleNamespace(kind=kind, subject=MANAGER, permissions=permissions)


def headers(token):
    return {"Authorization": f"Bearer {token}"}


class Authority:
    failure = None

    def require(self, token, permission):
        assert token == "manager" and permission == "quality:manage"
        if self.failure is not None:
            raise self.failure


def test_api_enforces_rbac_and_persists_manager_actions(settings, store):
    load(store, population(40, brightness=80))
    authority = Authority()
    with TestClient(create_app(settings, tokens=Tokens(), store=store, authority=authority)) as api:
        assert api.get("/v1/kpis").json() == {"code": "invalid_access_token"}
        assert api.get("/v1/kpis", headers=headers("unknown")).status_code == 401
        assert api.get("/v1/kpis", headers=headers("machine")).status_code == 403
        entries = api.get("/v1/kpis", headers=headers("reader")).json()
        assert entries[0]["kpis"]["inspections"] == 40
        assert api.post("/v1/runs", headers=headers("reader")).status_code == 403
        authority.failure = AuthorityError("inactive_session", 401)
        assert api.post("/v1/runs", headers=headers("manager")).status_code == 401
        authority.failure = AuthorityError("session_authority_unavailable", 503)
        assert api.post("/v1/runs", headers=headers("manager")).status_code == 503
        assert api.get("/v1/runs", headers=headers("reader")).json() == []
        authority.failure = None
        assert api.post("/v1/baselines", json={"product": "bottle", "limit": 40, "source": "operational"},
                        headers=headers("reader")).status_code == 403
        created = api.post("/v1/baselines", json={"product": "bottle", "limit": 40, "source": "operational"},
                           headers=headers("manager"))
        assert created.status_code == 201 and created.json()["size"] == 40 and "record_ids" not in created.json()
        future = {"product": "bottle", "created_after": "2999-01-01"}
        assert api.post("/v1/baselines", json=future, headers=headers("manager")
                        ).json() == {"code": "insufficient_baseline_records"}
        assert api.post("/v1/baselines", json={"product": "bottle", "extra": 1}, headers=headers("manager")
                        ).status_code == 422
        run = api.post("/v1/runs", headers=headers("manager"))
        assert run.status_code == 202 and run.json()["status"] == "queued"
        assert api.post("/v1/runs", headers=headers("manager")).json() == {"code": "run_in_progress"}
        assert api.get(f"/v1/runs/{run.json()['id']}", headers=headers("reader")).json()["trigger"] == "manual"
        store.raise_alert("k", "data_drift", "warning", "bottle", "operational", "Drift", {"family": "visual"})
        alert = api.get("/v1/alerts", headers=headers("reader")).json()[0]
        assert alert["automatic_action"] == "none"
        path = f"/v1/alerts/{alert['id']}/acknowledgements"
        assert api.post(path, json={"note": "Seen by shift lead"}, headers=headers("reader")).status_code == 403
        done = api.post(path, json={"note": "Seen by shift lead"}, headers=headers("manager"))
        assert done.json()["status"] == "acknowledged"
        assert api.post(path, json={"note": "Seen again"}, headers=headers("manager")).status_code == 409
        assert api.post(f"/v1/alerts/{uuid4()}/acknowledgements", json={"note": "Unknown alert"},
                        headers=headers("manager")).status_code == 404
        assert api.get("/health/ready").json() == {"status": "ok"}
