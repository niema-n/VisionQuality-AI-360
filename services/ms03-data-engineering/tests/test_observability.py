"""L16.1 - MS03 telemetry: protected /metrics, bounded error codes, catalogue state gauges without identifiers."""

import pytest
from sqlalchemy import create_engine, text
from vq360_observability import new_registry

from ms03_data_engineering.telemetry import DataTelemetry
from test_api import anonymous_client, env  # noqa: F401  (fixtures)

SCRAPE = "d" * 48
AUTH = {"Authorization": f"Bearer {SCRAPE}"}


@pytest.fixture
def scrape_token(tmp_path, monkeypatch):
    (tmp_path / "metrics-token").write_text(SCRAPE)
    monkeypatch.setenv("VQ360_METRICS_TOKEN_FILE", str(tmp_path / "metrics-token"))


def test_metrics_endpoint_is_protected_and_counts_by_route_template(scrape_token, anonymous_client):  # noqa: F811
    assert anonymous_client.get("/metrics").status_code == 401
    assert anonymous_client.get("/health/live").status_code == 200
    assert anonymous_client.get("/definitely-not-a-route").status_code == 404
    text_ = anonymous_client.get("/metrics", headers=AUTH).text
    assert 'vq360_http_requests_total{method="GET",route="/health/live",status="200"} 1' in text_
    assert 'route="unmatched",status="404"} 1' in text_ and "definitely-not" not in text_
    assert 'vq360_data_errors_total{code="not_found"} 1' in text_
    assert "vq360_data_catalogued_datasets 2" in text_ and SCRAPE not in text_


def test_endpoint_is_absent_without_a_token(anonymous_client, monkeypatch):  # noqa: F811
    monkeypatch.delenv("VQ360_METRICS_TOKEN_FILE", raising=False)
    from ms03_data_engineering.api.app import create_app

    assert create_app(anonymous_client.app.state.settings) is not None
    assert anonymous_client.get("/metrics", headers=AUTH).status_code in (404, 401)


def test_catalogue_gauges_use_only_closed_vocabularies():
    engine = create_engine("sqlite://")
    with engine.begin() as db:
        for sql in ("CREATE TABLE datasets (id TEXT)", "CREATE TABLE dataset_versions (version TEXT)",
                    "CREATE TABLE publications (layer TEXT)", "CREATE TABLE operations (state TEXT)"):
            db.execute(text(sql))
        db.execute(text("INSERT INTO datasets VALUES ('secret-dataset-id')"))
        db.execute(text("INSERT INTO dataset_versions VALUES ('" + "a" * 64 + "')"))
        db.execute(text("INSERT INTO publications VALUES ('gold'), ('gold'), ('bronze'), ('hacked')"))
        db.execute(text("INSERT INTO operations VALUES ('ready'), ('failed')"))
    registry = new_registry()
    DataTelemetry(registry, engine, 5)
    out = registry.render()
    assert 'vq360_data_publications_recorded{layer="gold"} 2' in out
    assert 'vq360_data_publications_recorded{layer="other"} 1' in out
    assert 'vq360_data_operations_recorded{state="failed"} 1' in out and "vq360_data_datasets_recorded 1" in out
    assert "secret-dataset-id" not in out and "a" * 64 not in out


def test_catalogue_outage_never_breaks_the_scrape():
    registry = new_registry()
    DataTelemetry(registry, create_engine("sqlite://"), 1)  # no tables: every query fails
    out = registry.render()
    assert "vq360_data_catalogued_datasets 1" in out
    assert 'vq360_metrics_collect_errors_total{metric="vq360_data_datasets_recorded"} 1' in out
