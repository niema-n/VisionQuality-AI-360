"""L16.1 - MS04 telemetry: protected /metrics, governance state gauges, bounded refusal codes, no model identity."""

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from vq360_jwt_contract import InvalidAccessToken, PrincipalType

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from ms04_registry.api import Settings, create_app  # noqa: E402

SCRAPE = "r" * 48
AUTH = {"Authorization": f"Bearer {SCRAPE}"}
ID = "a" * 32


class Tokens:
    def verify(self, value):
        if value != "reader":
            raise InvalidAccessToken()
        return SimpleNamespace(kind=PrincipalType.USER, subject="u", permissions={"models:read"})


@pytest.fixture
def api(tmp_path, monkeypatch):
    (tmp_path / "token").write_text(SCRAPE)
    monkeypatch.setenv("VQ360_METRICS_TOKEN_FILE", str(tmp_path / "token"))
    settings = Settings(database=tmp_path / "registry.db", qualification=True, mlflow_origin="http://127.0.0.1:9")
    with TestClient(create_app(settings, registry=SimpleNamespace(), tokens=Tokens(), authority=object())) as client:
        client.app.state.store.ingest(
            {"l07_run_id": ID, "name": "vq360-bottle-patchcore", "product": "bottle", "algorithm": "patchcore",
             "model_sha256": "b" * 64, "candidate": True}, lambda _: 1)
        yield client


def test_metrics_requires_the_scrape_token_not_a_user_token(api):
    assert api.get("/metrics").status_code == 401
    assert api.get("/metrics", headers={"Authorization": "Bearer reader"}).status_code == 401
    assert api.get("/metrics", headers=AUTH).status_code == 200


def test_governance_state_and_refusals_without_model_identity(api):
    assert api.get("/v1/models", headers={"Authorization": "Bearer reader"}).status_code == 200
    assert api.get("/v1/models").status_code == 401
    assert api.get("/v1/models", headers={"Authorization": "Bearer other"}).status_code == 401
    text = api.get("/metrics", headers=AUTH).text
    assert 'vq360_model_versions_recorded{status="CANDIDATE",nature="industrial"} 1' in text
    assert 'vq360_model_governance_errors_total{code="invalid_access_token"} 2' in text
    assert 'vq360_http_requests_total{method="GET",route="/v1/models",status="200"} 1' in text
    assert "vq360_model_tracking_up 0" in text  # the probe target is unreachable here
    for forbidden in (ID, "b" * 64, "patchcore", SCRAPE):
        assert forbidden not in text
