# ruff: noqa: E501
"""DEP.3C - prediction -> human review -> validated label -> MS05 evaluation: coverage, confusion, abstentions, idempotence."""

import pytest
from fastapi.testclient import TestClient
from prometheus_client.parser import text_string_to_metric_families
from test_predictive import NOW, Tokens, fact

from ms05_quality import performance
from ms05_quality.api import create_app
from ms05_quality.settings import Settings
from ms05_quality.store import Store

SCRAPE = "s" * 48
AUTH = {"Authorization": f"Bearer {SCRAPE}"}


@pytest.fixture
def settings(tmp_path, monkeypatch):
    path = tmp_path / "metrics-token"
    path.write_text(SCRAPE)
    monkeypatch.setenv("VQ360_METRICS_TOKEN_FILE", str(path))
    return Settings(database=tmp_path / "quality.db")


def labelled(created, verdict, *, flagged, abstain=False, revision=1, ident=None, qualification=None, model_version=None, **changes):
    row = fact(created, flagged=flagged, **changes)
    row.update(verdict=verdict, reviewed_at=created.isoformat(), revision=revision)
    if qualification:
        row["qualification"] = qualification
    if model_version:
        row["model_version"] = model_version
    if abstain:
        row["decision"] = "human_review_required"
    if ident:
        row["id"] = ident
    return row


def load(store, rows):
    store.upsert_records(rows, max(r["updated_at"] for r in rows), rows[-1]["id"])


def scrape(settings, store):
    with TestClient(create_app(settings, tokens=Tokens(), store=store, authority=object())) as api:
        text = api.get("/metrics", headers=AUTH).text
    return {(f.name, frozenset(s.labels.items())): s.value for f in text_string_to_metric_families(text) for s in f.samples}


def test_summary_keeps_abstentions_out_of_the_confusion_matrix():
    groups = [("defect", "experimental_anomaly", 1, 6), ("defect", "experimental_no_anomaly", 0, 2),
              ("normal", "experimental_anomaly", 1, 1), ("normal", "experimental_no_anomaly", 0, 9),
              ("defect", "human_review_required", 1, 4), ("normal", "human_review_required", 0, 3),
              (None, "experimental_no_anomaly", 0, 5), ("unresolved", "experimental_no_anomaly", 0, 1)]
    summary = performance.summarise(groups)
    assert summary["confusion"] == {"tp": 6, "fp": 1, "fn": 2, "tn": 9, "abstained_defect": 4, "abstained_normal": 3}
    assert summary["decided"] == 18 and summary["abstentions"] == 7 and summary["pending"] == 5 and summary["unresolved"] == 1
    assert summary["reviewed"] == 25 and summary["total"] == 31
    assert summary["label_coverage"] == pytest.approx(25 / 31)
    ratios = summary["ratios"]
    assert ratios["precision"] == pytest.approx(6 / 7) and ratios["recall"] == pytest.approx(6 / 8)
    assert ratios["false_positive_rate"] == pytest.approx(1 / 10) and ratios["accuracy"] == pytest.approx(15 / 18)
    assert ratios["f1"] == pytest.approx(2 * (6 / 7) * (6 / 8) / ((6 / 7) + (6 / 8)))


def test_summary_without_labels_reports_no_ratio_instead_of_inventing_one():
    summary = performance.summarise([(None, "experimental_no_anomaly", 0, 12)])
    assert summary["label_coverage"] == 0.0 and summary["decided"] == 0
    assert all(value is None for value in summary["ratios"].values())


def test_review_moves_a_fact_from_pending_to_labelled_and_a_replay_changes_nothing(settings):
    store = Store(settings.database)
    first = fact(NOW, flagged=True)
    load(store, [first])
    before = scrape(settings, store)
    assert before[("vq360_quality_labelled_records", frozenset({("data_origin", "production"), ("product", "bottle"), ("state", "pending")}))] == 1
    reviewed = dict(first, verdict="defect", reviewed_at=NOW.isoformat(), revision=1, updated_at=NOW.isoformat())
    load(store, [reviewed])
    load(store, [reviewed])  # replay of the same revision: idempotent
    after = scrape(settings, store)
    key = {("data_origin", "production"), ("product", "bottle")}
    assert after[("vq360_quality_labelled_records", frozenset({*key, ("state", "pending")}))] == 0
    assert after[("vq360_quality_labelled_records", frozenset({*key, ("state", "reviewed")}))] == 1
    assert after[("vq360_quality_confusion_records", frozenset({*key, ("cell", "tp")}))] == 1
    assert after[("vq360_quality_label_coverage_ratio", frozenset(key))] == 1.0
    assert after[("vq360_quality_records", frozenset(key))] == 1


def test_metrics_split_origins_and_stay_free_of_identifiers(settings):
    store = Store(settings.database)
    rows = [labelled(NOW, "defect", flagged=True), labelled(NOW, "normal", flagged=False),
            labelled(NOW, "normal", flagged=True, source="qualification"),
            labelled(NOW, "defect", flagged=True, abstain=True, product="screw", qualification="predictive_no_go")]
    load(store, rows)
    samples = scrape(settings, store)
    production = {("data_origin", "production"), ("product", "bottle")}
    qualification = {("data_origin", "qualification"), ("product", "bottle")}
    assert samples[("vq360_quality_confusion_records", frozenset({*production, ("cell", "tp")}))] == 1
    assert samples[("vq360_quality_confusion_records", frozenset({*production, ("cell", "tn")}))] == 1
    assert samples[("vq360_quality_confusion_records", frozenset({*qualification, ("cell", "fp")}))] == 1
    screw = {("data_origin", "production"), ("product", "screw")}
    assert samples[("vq360_quality_confusion_records", frozenset({*screw, ("cell", "abstained_defect")}))] == 1
    assert samples[("vq360_quality_confusion_records", frozenset({*screw, ("cell", "tp")}))] == 0  # an abstention is never a prediction
    assert ("vq360_quality_performance_ratio", frozenset({*screw, ("metric", "recall")})) not in samples  # nothing decided: no ratio
    assert samples[("vq360_quality_performance_ratio", frozenset({*production, ("metric", "precision")}))] == 1.0
    names = {name for name, _ in samples if name.startswith("vq360_quality_")}
    assert names >= {"vq360_quality_label_coverage_ratio", "vq360_quality_labelled_records",
                     "vq360_quality_confusion_records", "vq360_quality_performance_ratio"}
    labels = {k for _, labels in samples for k, _ in labels}
    assert labels.isdisjoint({"id", "inspection_id", "user", "username", "model_version", "path"})


def test_performance_report_carries_the_model_version_of_the_labelled_window():
    rows = [labelled(NOW, "defect" if i % 2 else "normal", flagged=bool(i % 2), model_version="b" * 64,
                     ident=f"00000000-0000-4000-8000-{i:012d}") for i in range(30)]
    report = performance.analyse(rows, "bottle", window=20, minimum=10, floor=0.5)
    assert report["status"] == "ok" and report["models"] == ["b" * 64]
    assert report["current"]["tp"] + report["current"]["tn"] == 20
