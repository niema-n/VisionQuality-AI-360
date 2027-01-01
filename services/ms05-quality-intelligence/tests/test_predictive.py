"""Experimental predictive-quality module: sealed synthetic bundle, rule B2 or abstention, Evidently monitoring."""

import json
import random
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from vq360_jwt_contract import InvalidAccessToken, PrincipalType

from ms05_quality import cycle, predictive
from ms05_quality.api import create_app
from ms05_quality.settings import Settings
from ms05_quality.store import Store

NOW = datetime(2026, 12, 29, 12, 0, tzinfo=UTC)
SUBJECT = UUID("1a828e28-f803-43cd-b37c-b1cd194bd1a0")
RUN_1, RUN_2 = str(uuid4()), str(uuid4())


def fact(created, *, flagged=False, product="bottle", source="operational", score=1.0, brightness=100.0):
    stamp = created.isoformat()
    return {"id": str(uuid4()), "product": product, "source": source, "created_at": stamp, "updated_at": stamp,
            "revision": 0, "verdict": None, "defect_type": None, "reviewed_at": None, "model": "patchcore",
            "model_version": "a" * 64, "registry_version": 1, "qualification": "experimental_candidate",
            "decision": "experimental_anomaly" if flagged else "experimental_no_anomaly",
            "above_threshold": flagged, "raw_score": score, "image_threshold": 2.0, "inference_ms": 400.0,
            "width": 96, "height": 72, "brightness": brightness, "contrast": 20.0, "red": 100, "green": 100,
            "blue": 100}


def history(days, per_day, *, flag_every=0, **changes):
    """``per_day`` inspections per day over ``days`` days ending at NOW; every ``flag_every``-th one is flagged."""
    rows, count = [], 0
    for day in range(days):
        for slot in range(per_day):
            count += 1
            created = NOW - timedelta(days=days - 1 - day, minutes=slot * 3 + 1)
            rows.append(fact(created, flagged=bool(flag_every) and count % flag_every == 0, **changes))
    return sorted(rows, key=lambda row: row["created_at"])


def load(store, rows):
    store.upsert_records(rows, rows[-1]["updated_at"], rows[-1]["id"])


# ---- bundle
def test_bundle_is_sealed_synthetic_and_never_promotable():
    bundle = predictive.load_bundle()
    assert bundle["origin"] == "synthetic" and bundle["promotable"] is False
    assert bundle["scientific_verdict"] == "NO-GO" and bundle["decision"]["exploratory_go"] is False
    assert bundle["integrity"]["verified"] and len(bundle["non_promotion_reasons"]) >= 4
    codes = {item["code"] for item in bundle["non_promotion_reasons"]}
    assert {"no_gain_over_baseline", "scientific_no_go", "synthetic_only"} <= codes
    assert bundle["reference_rule"]["status"] == "unqualified_business_reference"
    assert bundle["mlflow"]["registered_models"] == 0
    central = bundle["mlflow"]["central"]
    assert central["tracking"].startswith("MS04") and central["key_tag"] == "l15ter_key"
    assert set(central["runs"]) == {"fit", "test"}
    assert {run["tags"]["promotable"] for run in central["runs"].values()} == {"false"}
    assert central["model_registry"]["unchanged"] is True and all(len(key) == 64 for key in central["keys"].values())
    assert {run["tags"]["promotable"] for run in bundle["mlflow"]["runs"].values()} == {"false"}
    assert set(bundle["datasets"]) == {"synthetic-campaign-A", "synthetic-control-0", "synthetic-stress-B"}


def test_tampered_or_promotable_bundle_is_refused(tmp_path):
    sealed = json.loads(predictive.BUNDLE.read_text(encoding="utf-8"))
    changed = json.loads(json.dumps(sealed))
    changed["content"]["decision"]["exploratory_go"] = True
    path = tmp_path / "tampered.json"
    path.write_text(json.dumps(changed), encoding="utf-8")
    with pytest.raises(predictive.BundleError, match="integrity"):
        predictive.load_bundle.__wrapped__(path)
    promoted = json.loads(json.dumps(sealed))
    promoted["content"]["promotable"] = True
    promoted["content_sha256"] = __import__("hashlib").sha256(predictive._canonical(promoted["content"])).hexdigest()
    path.write_text(json.dumps(promoted), encoding="utf-8")
    with pytest.raises(predictive.BundleError, match="non_promotable"):
        predictive.load_bundle.__wrapped__(path)
    with pytest.raises(predictive.BundleError, match="unreadable"):
        predictive.load_bundle.__wrapped__(tmp_path / "missing.json")


# ---- rule B2 / abstention
def test_real_data_abstains_until_the_window_and_history_are_sufficient():
    short = predictive.reference(history(3, 30), "bottle", "operational", now=NOW)
    assert short["status"] == "abstained" and short["abstention_reasons"] == ["history_too_short"]
    assert short["signal"] is None and short["flag_rate_24h"] is None and short["qualified"] is False
    sparse = predictive.reference(history(20, 5), "bottle", "operational", now=NOW)
    assert sparse["abstention_reasons"] == ["window_too_small"]
    empty = predictive.reference([], "bottle", "operational", now=NOW)
    assert {"no_inspections", "window_too_small", "history_too_short"} <= set(empty["abstention_reasons"])


def test_screw_and_non_production_sources_always_abstain():
    rows = history(20, 30, flag_every=2)
    assert "screw_predictive_no_go" in predictive.reference(rows, "screw", "operational", now=NOW)["abstention_reasons"]
    lab = predictive.reference(rows, "bottle", "qualification", now=NOW)
    assert lab["status"] == "abstained" and lab["abstention_reasons"] == ["not_production_source"]


def test_eligible_rule_is_computed_unqualified_and_without_action():
    threshold = predictive.load_bundle()["reference_rule"]["threshold"]
    high = predictive.reference(history(20, 30, flag_every=2), "bottle", "operational", now=NOW)
    assert high["status"] == "reference_computed" and high["abstention_reasons"] == []
    assert high["flag_rate_24h"] == pytest.approx(.5, abs=.05) and high["flag_rate_24h"] >= threshold
    assert high["signal"] == "above_rule_threshold"
    low = predictive.reference(history(20, 30, flag_every=20), "bottle", "operational", now=NOW)
    assert low["signal"] == "below_rule_threshold" and low["flag_rate_24h"] < threshold
    for result in (high, low):
        assert result["qualified"] is False and result["promotable"] is False and result["experimental"] is True
        assert result["automatic_action"] == "none" and result["origin"] == "operational"
        assert "conformity" in result["meaning"]
        assert result["rule"]["calibrated_on"] == "synthetic validation split only"


# ---- Evidently monitoring
def hourly(hours, *, shift_after=None):
    rng = random.Random(7)
    rows = []
    for hour in range(hours):
        shifted = shift_after is not None and hour >= shift_after
        for slot in range(6):
            created = NOW - timedelta(hours=hours - hour, minutes=slot * 9)
            rows.append(fact(created, flagged=rng.random() < (.8 if shifted else .1), brightness=rng.gauss(100, 3),
                             score=rng.gauss(1.9 if shifted else 1.0, .1)))
    return rows


def test_monitoring_waits_for_enough_hours_then_detects_a_distribution_shift():
    assert predictive.monitor(hourly(10))["status"] == "insufficient_data"
    stable = predictive.monitor(hourly(60))
    assert stable["status"] == "ok" and stable["engine"] == "evidently" and stable["dataset_drift"] is False
    shifted = predictive.monitor(hourly(60, shift_after=30))
    assert shifted["dataset_drift"] is True and shifted["columns"]["flag_rate"]["drifted"] is True
    assert "no alert" in shifted["interpretation"]


# ---- Prefect cycle task
@pytest.fixture
def settings(tmp_path):
    return Settings(database=tmp_path / "quality.db")


@pytest.fixture
def store(settings):
    return Store(settings.database)


def test_cycle_is_idempotent_isolated_per_scope_and_raises_no_alert(settings, store):
    load(store, history(3, 30) + history(3, 30, source="qualification") + history(3, 30, product="screw"))
    first = cycle.compute_predictive(settings, store, RUN_1)
    assert first == {"scopes": 3, "abstained": 3, "alerts_raised": 0}
    assert cycle.compute_predictive(settings, store, RUN_1) == {"scopes": 0, "abstained": 0, "alerts_raised": 0}
    reports = store.reports("predictive", None, None, 20)
    assert len(reports) == 3 and {item["source"] for item in reports} == {"operational", "qualification"}
    assert all(item["payload"]["qualified"] is False for item in reports)
    assert all(item["payload"]["bundle"] == "l15ter-synthetic-v1" for item in reports)
    assert all(item["payload"]["monitoring"]["status"] == "insufficient_data" for item in reports)
    cycle.evaluate_alerts(settings, store, RUN_1)
    assert store.alerts(None, None, 50) == []
    assert cycle.compute_predictive(settings, store, RUN_2)["scopes"] == 3


# ---- API: JWT / RBAC / isolation
class Tokens:
    def verify(self, value):
        rights = {"reader": (PrincipalType.USER, {"quality:read"}), "nobody": (PrincipalType.USER, set()),
                  "machine": (PrincipalType.SERVICE, {"quality:read"})}
        if value not in rights:
            raise InvalidAccessToken()
        kind, permissions = rights[value]
        return SimpleNamespace(kind=kind, subject=SUBJECT, permissions=permissions)


def headers(token):
    return {"Authorization": f"Bearer {token}"}


def test_api_requires_a_user_with_quality_read_and_keeps_origins_apart(settings, store):
    load(store, history(20, 30, flag_every=2) + history(20, 30, flag_every=2, source="qualification"))
    with TestClient(create_app(settings, tokens=Tokens(), store=store, authority=object())) as api:
        for path in ("/v1/predictive/experiment", "/v1/predictive/reference?product=bottle",
                     "/v1/predictive-reports"):
            assert api.get(path).status_code == 401
            assert api.get(path, headers=headers("unknown")).status_code == 401
            assert api.get(path, headers=headers("nobody")).status_code == 403
            assert api.get(path, headers=headers("machine")).status_code == 403
        assert api.get("/v1/predictive/reference").status_code == 401
        experiment = api.get("/v1/predictive/experiment", headers=headers("reader")).json()
        assert experiment["origin"] == "synthetic" and experiment["promotable"] is False
        assert api.get("/v1/predictive/experiment", headers=headers("reader")).headers["cache-control"] == "no-store"
        live = api.get("/v1/predictive/reference?product=bottle", headers=headers("reader")).json()
        assert live["origin"] == "operational" and live["status"] in {"reference_computed", "abstained"}
        lab = api.get("/v1/predictive/reference?product=bottle&source=qualification", headers=headers("reader")).json()
        assert lab["origin"] == "qualification" and lab["status"] == "abstained"
        screw = api.get("/v1/predictive/reference?product=screw", headers=headers("reader")).json()
        assert screw["status"] == "abstained"
        bad = "/v1/predictive/reference?product=Bad Name"
        assert api.get(bad, headers=headers("reader")).status_code == 422
        simulated = "/v1/predictive/reference?product=bottle&source=simulation"
        assert api.get(simulated, headers=headers("reader")).status_code == 422
        assert live["automatic_action"] == "none"


def test_api_reports_the_cycle_output_and_503s_on_a_broken_bundle(settings, store, monkeypatch):
    load(store, history(3, 30))
    cycle.compute_predictive(settings, store, RUN_1)
    with TestClient(create_app(settings, tokens=Tokens(), store=store, authority=object())) as api:
        listed = api.get("/v1/predictive-reports?product=bottle", headers=headers("reader")).json()
        assert len(listed) == 1 and listed[0]["kind"] == "predictive" and listed[0]["status"] == "abstained"

        def broken(*_):
            raise predictive.BundleError("bundle_integrity_failed")

        monkeypatch.setattr(predictive, "load_bundle", broken)
        failed = api.get("/v1/predictive/experiment", headers=headers("reader"))
        assert failed.status_code == 503 and failed.json() == {"code": "bundle_integrity_failed"}
        assert api.get("/v1/predictive/reference?product=bottle", headers=headers("reader")).status_code == 503
