# ruff: noqa: E501
"""L16.1 - MS01 telemetry: protected /metrics, inspections by data origin, replays, reviews, refusals."""

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_workflow import Authority, Clients, Tokens, annotate, headers, submit  # noqa: E402

from ms01_inspection.api import Settings, create_app  # noqa: E402

SCRAPE = "i" * 48
AUTH = {"Authorization": f"Bearer {SCRAPE}"}


@pytest.fixture
def api(tmp_path, monkeypatch):
    (tmp_path / "token").write_text(SCRAPE)
    monkeypatch.setenv("VQ360_METRICS_TOKEN_FILE", str(tmp_path / "token"))
    excluded = tmp_path / "blocked.txt"
    excluded.write_text(f"{'0' * 64}\n", encoding="ascii")
    settings = Settings(database=tmp_path / "state.db", excluded_hashes=excluded, qualification=True)
    with TestClient(create_app(settings, tokens=Tokens(), authority=Authority(), clients=Clients())) as client:
        yield client


def test_metrics_requires_the_scrape_token(api):
    assert api.get("/metrics").status_code == 401
    assert api.get("/metrics", headers=headers("owner")).status_code == 401
    assert api.get("/metrics", headers=AUTH).status_code == 200


def test_inspections_are_counted_by_origin_without_identity_or_hash(api):
    created = submit(api, key="image-0001", product="bottle", source="operational").json()
    submit(api, key="image-0001", product="bottle", source="operational")  # replay: nothing stored
    submit(api, key="image-0002", value=30, product="bottle", source="qualification")
    submit(api, key="image-0003", value=40, product="screw", source="operational")
    assert annotate(api, created["id"], created["revision"]).status_code == 201
    api.get(f"/v1/inspections/{created['id']}", headers=headers("owner"))
    text = api.get("/metrics", headers=AUTH).text
    assert 'vq360_inspections_total{product="bottle",data_origin="production",decision="experimental_anomaly"} 1' in text
    assert 'vq360_inspections_total{product="bottle",data_origin="qualification",decision="experimental_anomaly"} 1' in text
    assert 'vq360_inspections_total{product="screw",data_origin="production",decision="human_review_required"} 1' in text
    assert 'vq360_inspections_replayed_total{product="bottle"} 1' in text
    assert 'vq360_reviews_total{verdict="normal"} 1' in text
    assert 'route="/v1/inspections/{inspection_id}",status="200"} 1' in text
    for secret in (created["id"], created["sha256"], created["owner"], SCRAPE):
        assert secret not in text


def test_refusals_are_counted_by_stable_code(api):
    assert submit(api, key="image-0009", token="nobody").status_code in (401, 403)
    text = api.get("/metrics", headers=AUTH).text
    assert "vq360_workflow_errors_total{code=" in text
