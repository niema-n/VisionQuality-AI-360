"""L16.1 - MS05 telemetry: protected /metrics, Prometheus-parsable exposition, bounded labels, origins kept apart."""

import pytest
from fastapi.testclient import TestClient
from prometheus_client.parser import text_string_to_metric_families
from test_predictive import Tokens, headers, history, load

from ms05_quality.api import create_app
from ms05_quality.settings import Settings
from ms05_quality.store import Store

SCRAPE = "s" * 48
AUTH = {"Authorization": f"Bearer {SCRAPE}"}


@pytest.fixture
def settings(tmp_path):
    return Settings(database=tmp_path / "quality.db")


@pytest.fixture
def token_file(tmp_path, monkeypatch):
    path = tmp_path / "metrics-token"
    path.write_text(SCRAPE)
    monkeypatch.setenv("VQ360_METRICS_TOKEN_FILE", str(path))
    return path


def client(settings, store):
    return TestClient(create_app(settings, tokens=Tokens(), store=store, authority=object()))


def test_metrics_endpoint_is_closed_without_a_configured_token(settings, monkeypatch):
    monkeypatch.delenv("VQ360_METRICS_TOKEN_FILE", raising=False)
    with client(settings, Store(settings.database)) as api:
        assert api.get("/metrics").status_code == 404
        assert api.get("/metrics", headers=AUTH).status_code == 404


def test_metrics_endpoint_needs_the_scrape_token_not_a_user_token(settings, token_file):
    with client(settings, Store(settings.database)) as api:
        assert api.get("/metrics").status_code == 401
        assert api.get("/metrics", headers=headers("reader")).status_code == 401  # a user JWT is not a scrape token
        assert api.get("/metrics", headers={"Authorization": "Bearer " + "x" * 48}).status_code == 401
        response = api.get("/metrics", headers=AUTH)
        assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
        assert response.headers["content-type"].startswith("text/plain; version=0.0.4")


def test_exposition_is_parsed_by_the_reference_prometheus_parser(settings, token_file):
    store = Store(settings.database)
    load(store, history(2, 30) + history(2, 30, source="qualification"))
    with client(settings, store) as api:
        api.get("/v1/predictive/experiment", headers=headers("reader"))
        text = api.get("/metrics", headers=AUTH).text
    families = {family.name: family for family in text_string_to_metric_families(text)}
    assert families["vq360_http_requests"].type == "counter"
    assert families["vq360_http_request_duration_seconds"].type == "histogram"
    assert families["vq360_process_cpu_seconds"].type == "counter"
    assert all(name.startswith("vq360_") for name in families)
    assert SCRAPE not in text and "Bearer" not in text


def test_http_metrics_use_route_templates_and_stay_bounded(settings, token_file):
    with client(settings, Store(settings.database)) as api:
        api.get("/v1/predictive/experiment", headers=headers("reader"))
        api.get("/v1/predictive/experiment")  # 401
        for index in range(300):  # a scan must not create 300 series
            api.get(f"/v1/nothing-{index}")
        text = api.get("/metrics", headers=AUTH).text
    assert 'vq360_http_requests_total{method="GET",route="/v1/predictive/experiment",status="200"} 1' in text
    assert 'vq360_http_requests_total{method="GET",route="/v1/predictive/experiment",status="401"} 1' in text
    assert 'route="unmatched",status="404"} 300' in text
    assert "nothing-" not in text and text.count("vq360_http_requests_total{") < 10


def test_state_gauges_keep_production_and_qualification_apart(settings, token_file):
    store = Store(settings.database)
    load(store, history(2, 30) + history(1, 10, source="qualification"))
    store.raise_alert("backlog:bottle:operational", "review_backlog", "warning", "bottle", "operational", "t", {})
    with client(settings, store) as api:
        text = api.get("/metrics", headers=AUTH).text
    assert 'vq360_quality_alerts_open{kind="review_backlog",severity="warning"} 1' in text
    assert 'vq360_quality_records{product="bottle",data_origin="production"} 60' in text
    assert 'vq360_quality_records{product="bottle",data_origin="qualification"} 10' in text
    assert "vq360_quality_source_up 1" in text


def test_a_failing_store_never_breaks_the_scrape(settings, token_file):
    store = Store(settings.database)
    with client(settings, store) as api:
        store.connect = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("db down"))
        response = api.get("/metrics", headers=AUTH)
    assert response.status_code == 200 and "vq360_http_requests_in_flight" in response.text
    assert 'vq360_metrics_collect_errors_total{metric="vq360_quality_alerts_open"}' in response.text


def test_instrumentation_off_removes_the_endpoint(settings, token_file, monkeypatch):
    monkeypatch.setenv("VQ360_METRICS_ENABLED", "false")
    with client(settings, Store(settings.database)) as api:
        assert api.get("/metrics", headers=AUTH).status_code == 404
        assert api.get("/v1/predictive/experiment", headers=headers("reader")).status_code == 200
