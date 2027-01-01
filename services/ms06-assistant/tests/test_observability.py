"""L16.1 - MS06 telemetry: protected /metrics, turn outcomes, bounded codes, no conversation or prompt content."""

import pytest
from fastapi.testclient import TestClient
from test_assistant import API, AUTH, components, new, send  # noqa: F401  (fixtures)

from ms06_assistant.api import create_app

SCRAPE = "a" * 48
SCRAPE_AUTH = {"Authorization": f"Bearer {SCRAPE}"}


@pytest.fixture
def metered(components, tmp_path, monkeypatch):  # noqa: F811
    (tmp_path / "metrics-token").write_text(SCRAPE)
    monkeypatch.setenv("VQ360_METRICS_TOKEN_FILE", str(tmp_path / "metrics-token"))
    config, verifiers, business, model, _ = components
    with TestClient(create_app(config, verifiers=verifiers, model=model, business=business)) as service:
        yield service


def test_metrics_is_protected_and_counts_turns_without_content(metered):
    assert metered.get("/metrics").status_code == 401
    assert metered.get("/metrics", headers=AUTH).status_code == 401  # a user JWT is no scrape token
    path = new(metered)
    answered = send(metered, path, **{"x-ms04-authorization": "Bearer access-vq360-ms04"})
    assert answered.status_code == 201
    assert metered.post(API, json={"title": "x"}).status_code == 401
    text = metered.get("/metrics", headers=SCRAPE_AUTH).text
    assert 'vq360_assistant_turns_total{status="evidence"} 1' in text
    assert "vq360_assistant_turn_seconds_count 1" in text and "vq360_assistant_turns_in_progress 0" in text
    assert 'route="/v1/conversations/{conversation_id}/turns",status="201"} 1' in text
    for private in ("Consulte les produits", "ceramic_cap", SCRAPE, path.rsplit("/", 1)[-1]):
        assert private not in text
