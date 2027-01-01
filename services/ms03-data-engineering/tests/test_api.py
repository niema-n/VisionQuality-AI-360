"""FastAPI endpoint, HTTP error and OpenAPI contract tests (synthetic dataset, reports produced by the CLI path)."""

from __future__ import annotations

import json
import shutil
from io import BytesIO
from pathlib import Path
from time import time

import pytest
from fastapi.testclient import TestClient

from ms03_data_engineering.api.app import create_app
from ms03_data_engineering.application.audit_runner import run_catalogued_audit
from ms03_data_engineering.cli import main as cli_main
from ms03_data_engineering.configuration.settings import Settings
from ms03_data_engineering.infrastructure.catalog import load_catalog

SERVICE_DIR = Path(__file__).resolve().parents[1]
OPENAPI_FILE = SERVICE_DIR / "docs" / "openapi.json"
EXPECTED_PATHS = {
    "/health/live", "/health/ready", "/api/v1/info", "/api/v1/datasets",
    "/api/v1/datasets/{dataset_id}/profile", "/api/v1/datasets/{dataset_id}/quality",
}
CATALOGUE_PATHS = {
    "/api/v1/catalogue", "/api/v1/catalogue/{dataset_id}/versions",
    "/api/v1/catalogue/{dataset_id}/versions/{version}/publications", "/api/v1/operations/{operation_id}",
}


@pytest.fixture
def env(tmp_path, make_dataset, config_file) -> Settings:
    make_dataset()  # tmp_path/toy
    cfg_dir = tmp_path / "cfg"
    cfg_dir.mkdir()
    shutil.copyfile(config_file, cfg_dir / "toy.json")
    (cfg_dir / "catalog.json").write_text(json.dumps({"schema_version": "1.0", "datasets": [
        {"dataset_id": "toy-set", "dataset_name": "toyset", "product_category": "widget",
         "dataset_dir": "toy", "audit_config": "toy.json", "license": "synthetic"},
        {"dataset_id": "toy-noreport", "dataset_name": "toyset", "product_category": "widget",
         "dataset_dir": "toy", "audit_config": "toy.json"},
    ]}), encoding="utf-8")
    (tmp_path / "reports").mkdir()
    settings = Settings(_env_file=None, config_dir=cfg_dir, datasets_root=tmp_path, reports_root=tmp_path / "reports")
    run = run_catalogued_audit("toy-set", load_catalog(cfg_dir, "catalog.json"), settings)
    assert run.decision == "PASS"
    return settings


@pytest.fixture
def anonymous_client(env, issuers, monkeypatch) -> TestClient:
    app = create_app(env)

    def jwks(request, *, timeout):
        assert request.full_url == env.jwks_url and timeout == 2
        return BytesIO(json.dumps({"keys": [issuers[0].jwk]}).encode())

    monkeypatch.setattr(app.state.auth_tokens._opener, "open", jwks)
    return TestClient(app)


@pytest.fixture
def client(anonymous_client, issuers) -> TestClient:
    anonymous_client.headers["Authorization"] = "Bearer " + issuers[0].token()
    return anonymous_client


def test_health_endpoints(anonymous_client):
    assert anonymous_client.get("/health/live").json() == {"status": "alive"}
    ready = anonymous_client.get("/health/ready")
    assert ready.status_code == 200 and ready.json()["status"] == "ready"


def test_ready_reports_503_when_reports_root_missing(env):
    shutil.rmtree(env.reports_root)
    response = TestClient(create_app(env)).get("/health/ready")
    assert response.status_code == 503
    assert response.json()["checks"]["reports_root_readable"] is False


def test_info(client):
    body = client.get("/api/v1/info").json()
    assert body["service"] == "ms03-data-engineering" and body["api_version"] == "v1"
    assert body["catalog_datasets"] == 2 and "1.1" in body["supported_report_schemas"]


def test_list_datasets_reports_availability(client):
    body = client.get("/api/v1/datasets").json()
    assert body["count"] == 2
    flags = {d["dataset_id"]: d["reports"] for d in body["datasets"]}
    assert flags == {"toy-noreport": {"profile": False, "quality": False}, "toy-set": {"profile": True, "quality": True}}


def test_profile_and_quality(client):
    profile = client.get("/api/v1/datasets/toy-set/profile")
    assert profile.status_code == 200
    assert (profile.json()["n_images"], profile.json()["n_masks"]) == (7, 2)
    quality = client.get("/api/v1/datasets/toy-set/quality")
    assert quality.status_code == 200 and quality.json()["decision"] == "PASS"
    assert quality.json()["summary"]["demo_training_status"] == {"unknown": 7}


def test_reports_are_read_not_recomputed(client, env):
    path = env.reports_root / "toy-set" / "dataset_profile.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["n_images"] = 12345  # a recomputation would return 7
    path.write_text(json.dumps(data), encoding="utf-8")
    assert client.get("/api/v1/datasets/toy-set/profile").json()["n_images"] == 12345


@pytest.mark.parametrize(
    ("url", "status", "code"),
    [
        ("/api/v1/datasets/unknown-set/profile", 404, "dataset_not_found"),
        ("/api/v1/datasets/toy-noreport/profile", 404, "report_not_found"),
        ("/api/v1/datasets/toy-noreport/quality", 404, "report_not_found"),
        ("/api/v1/datasets/Toy-Set/profile", 422, "invalid_request"),
        ("/api/v1/datasets/toy-set/raw", 404, "not_found"),
        ("/api/v1/nope", 404, "not_found"),
    ],
)
def test_http_errors(client, url, status, code):
    response = client.get(url)
    assert response.status_code == status, response.text
    assert response.json()["error"]["code"] == code


@pytest.mark.parametrize(
    "url",
    ["/api/v1/datasets/..%2F..%2Fetc/profile", "/api/v1/datasets/%2Fetc%2Fpasswd/quality",
     "/api/v1/datasets/../../etc/profile", "/api/v1/datasets/toy-set%00/profile", "/api/v1/datasets/C:%5Cx/profile"],
)
def test_path_traversal_attempts_rejected(client, url):
    response = client.get(url)
    assert response.status_code in (404, 422), response.text
    assert response.json()["error"]["code"] in ("not_found", "invalid_request", "dataset_not_found")


def test_query_parameters_cannot_inject_paths(client):
    response = client.get("/api/v1/datasets/toy-set/profile", params={"path": "/etc/passwd", "reports_root": "/"})
    assert response.status_code == 200 and response.json()["dataset_name"] == "toyset"


def test_method_not_allowed(client):
    response = client.post("/api/v1/datasets/toy-set/profile")
    assert response.status_code == 405 and response.json()["error"]["code"] == "method_not_allowed"


@pytest.mark.parametrize(
    ("content", "fragment"),
    [
        ("{not json", "not valid JSON"),
        ("[1, 2]", "JSON object"),
        (json.dumps({"schema_version": "9.9", "dataset_name": "toyset", "product_category": "widget"}), "schema_version"),
        (json.dumps({"schema_version": "1.1", "dataset_name": "other", "product_category": "widget"}), "belong"),
        (json.dumps({"schema_version": "1.1", "dataset_name": "toyset", "product_category": "widget"}), "violates"),
    ],
    ids=["invalid_json", "not_object", "bad_schema_version", "other_dataset", "schema_violation"],
)
def test_corrupted_reports_give_500(client, env, content, fragment):
    (env.reports_root / "toy-set" / "dataset_quality_report.json").write_text(content, encoding="utf-8")
    response = client.get("/api/v1/datasets/toy-set/quality")
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "report_unreadable" and fragment in response.json()["error"]["message"]


def test_cli_uses_catalogue_only(env, monkeypatch, capsys):
    for key, value in {"MS03_CONFIG_DIR": env.config_dir, "MS03_DATASETS_ROOT": env.datasets_root,
                       "MS03_REPORTS_ROOT": env.reports_root}.items():
        monkeypatch.setenv(key, str(value))
    assert cli_main(["toy-set"]) == 0
    assert "PASS: dataset=toy-set images=7" in capsys.readouterr().out
    assert cli_main(["../toy"]) == 2
    assert cli_main(["unknown-set"]) == 2


def test_openapi_contract(client):
    spec = client.get("/openapi.json").json()
    assert set(spec["paths"]) == EXPECTED_PATHS | CATALOGUE_PATHS
    for path in EXPECTED_PATHS | CATALOGUE_PATHS:
        operations = spec["paths"][path]
        if path == "/api/v1/catalogue/{dataset_id}/versions/{version}/publications":
            assert set(operations) == {"get", "post"}
            assert operations["post"]["security"] == [{"BearerAuth": []}]
            assert {"200", "401", "403", "404", "409", "422", "503"} <= operations["post"]["responses"].keys()
        else:
            assert list(operations) == ["get"]
        if path.startswith("/api/v1/"):
            assert operations["get"]["security"] == [{"BearerAuth": []}]
            assert {"401", "403"} <= set(operations["get"]["responses"])
        else:
            assert "security" not in operations["get"]
    for name in ("DatasetProfile", "QualityReport", "DatasetList", "ErrorResponse", "Readiness", "ServiceInfo"):
        assert name in spec["components"]["schemas"]
    # Committed contract (docs/openapi.json) must match the served one.
    assert OPENAPI_FILE.is_file(), "generate docs/openapi.json (see README)"
    assert json.loads(OPENAPI_FILE.read_text(encoding="utf-8")) == spec


@pytest.mark.parametrize("path", sorted(path.replace("{dataset_id}", "toy-set") for path in EXPECTED_PATHS
                                        if path.startswith("/api/v1/")))
def test_all_business_routes_require_bearer(anonymous_client, path):
    response = anonymous_client.get(path)
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"
    assert response.json()["error"]["code"] == "unauthenticated"


@pytest.mark.parametrize(
    "claims,headers,algorithm",
    [
        ({"iss": "https://other.example.test"}, {}, "RS256"),
        ({"aud": "vq360-ms07"}, {}, "RS256"),
        ({"aud": ["vq360-ms03"]}, {}, "RS256"),
        ({"sub": "invalid-subject"}, {}, "RS256"),
        ({"principal_type": "refresh"}, {}, "RS256"),
        ({"principal_type": "service"}, {}, "RS256"),
        ({"permissions": ["models:read"]}, {}, "RS256"),
        ({"permissions": ["datasets:read", "datasets:read"]}, {}, "RS256"),
        ({}, {"typ": "JWT"}, "RS256"),
        ({}, {"jku": "https://other.example.test/jwks.json"}, "RS256"),
        ({}, {}, "RS384"),
        ({}, {}, "none"),
    ],
)
def test_out_of_contract_tokens_return_401(anonymous_client, issuers, claims, headers, algorithm):
    access = issuers[0].token(claims=claims, headers=headers, algorithm=algorithm)
    response = anonymous_client.get("/api/v1/info", headers={"Authorization": f"Bearer {access}"})
    assert response.status_code == 401


def test_expired_access_token(anonymous_client, issuers):
    expired = int(time()) - 10
    access = issuers[0].token(claims={"iat": expired - 60, "nbf": expired - 60, "exp": expired})
    assert anonymous_client.get("/api/v1/info", headers={"Authorization": f"Bearer {access}"}).status_code == 401


def test_forged_signature_with_known_kid(anonymous_client, issuers):
    access = issuers[1].token(headers={"kid": issuers[0].jwk["kid"]})
    assert anonymous_client.get("/api/v1/info", headers={"Authorization": f"Bearer {access}"}).status_code == 401


@pytest.mark.parametrize("permissions", [[], ["datasets:write"]])
def test_valid_token_without_read_permission(anonymous_client, issuers, permissions):
    access = issuers[0].token(claims={"permissions": permissions})
    response = anonymous_client.get("/api/v1/datasets", headers={"Authorization": f"Bearer {access}"})
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden"


def test_persisted_catalogue_fails_closed_without_a_database(anonymous_client, issuers):
    path = "/api/v1/catalogue"
    assert anonymous_client.get(path).status_code == 401
    for claims, status in (
        ({"aud": "vq360-ms07"}, 401),
        ({"permissions": ["datasets:write"]}, 403),
        ({"exp": int(time()) - 1}, 401),
        ({}, 503),
    ):
        headers = {"Authorization": "Bearer " + issuers[0].token(claims=claims)}
        assert anonymous_client.get(path, headers=headers).status_code == status
    assert anonymous_client.post(path).status_code == 405
