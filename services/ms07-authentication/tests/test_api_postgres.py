"""Regression tests against real PostgreSQL and the normal FastAPI routes."""

import hashlib
import json
import secrets
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from ms07_authentication.api.app import create_app
from ms07_authentication.domain.errors import Conflict, Forbidden, Unauthenticated
from ms07_authentication.domain.models import Audience, PrincipalType, Role
from ms07_authentication.jwt_contract import AccessTokenVerifier

pytestmark = pytest.mark.postgres


def _login(api, username, password, *, audience=Audience.AUTH, status=200):
    response = api.post("/v1/auth/login", json={"username": username, "password": password, "audience": audience})
    assert response.status_code == status
    if status == 200:
        assert response.headers["Cache-Control"] == "no-store"
        assert response.json()["token_type"] == "Bearer"
    elif status == 401:
        assert response.headers["WWW-Authenticate"] == "Bearer"
    return response


def _bearer(pair):
    return {"Authorization": f"Bearer {pair['access_token']}"}


def _create_user(api, admin, username="normal-viewer"):
    password = secrets.token_urlsafe(32)
    response = api.post("/v1/users", headers=admin[1], json={"username": username, "password": password})
    assert response.status_code == 201
    assert "password_hash" not in response.json()
    return response.json()["id"], password


def _refresh(api, token):
    return api.post("/v1/auth/refresh", json={"refresh_token": token})


def test_wrong_login_disabled_user_and_revoked_session(api, admin):
    user_id, password = _create_user(api, admin)
    bad = _login(api, "normal-viewer", secrets.token_urlsafe(32), status=401)
    unknown = _login(api, "unknown-user", password, status=401)
    assert bad.json() == unknown.json()
    pair = _login(api, "normal-viewer", password).json()
    assert api.put(f"/v1/users/{user_id}/disabled", headers=admin[1]).status_code == 200
    assert _login(api, "normal-viewer", password, status=401).json() == bad.json()
    assert api.get("/v1/auth/profile", headers=_bearer(pair)).status_code == 401
    assert _refresh(api, pair["refresh_token"]).status_code == 401
    events = api.get("/v1/security-events", headers=admin[1]).json()
    assert {"login_failed", "account_disabled"} <= {event["event"] for event in events}
    assert all("username" not in event and "password" not in event for event in events)


def test_reenabled_account_signs_in_again_without_reviving_old_sessions(api, admin):
    user_id, password = _create_user(api, admin)
    old = _login(api, "normal-viewer", password).json()
    viewer = _bearer(old)
    assert api.put(f"/v1/users/{user_id}/enabled", headers=viewer).status_code == 403
    assert api.put(f"/v1/users/{user_id}/enabled", headers=admin[1]).status_code == 200  # idempotent when active
    assert api.put(f"/v1/users/{user_id}/disabled", headers=admin[1]).status_code == 200
    assert _login(api, "normal-viewer", password, status=401)
    restored = api.put(f"/v1/users/{user_id}/enabled", headers=admin[1])
    assert restored.status_code == 200 and restored.json()["disabled_at"] is None
    assert api.get("/v1/auth/profile", headers=viewer).status_code == 401
    assert _refresh(api, old["refresh_token"]).status_code == 401
    fresh = _login(api, "normal-viewer", password).json()
    assert api.get("/v1/auth/profile", headers=_bearer(fresh)).status_code == 200
    assert api.put(f"/v1/users/{uuid4()}/enabled", headers=admin[1]).status_code == 404
    events = [event["event"] for event in api.get("/v1/security-events", headers=admin[1]).json()]
    assert events.count("account_enabled") == 1


def test_rbac_prevents_self_promotion_and_revokes_on_changes(api, admin):
    user_id, password = _create_user(api, admin)
    viewer = _bearer(_login(api, "normal-viewer", password).json())
    assert api.get("/v1/users").status_code == 401
    assert api.get("/v1/users", headers=viewer).status_code == 403
    assert api.get("/v1/security-events", headers=viewer).status_code == 403
    assert api.put(f"/v1/users/{user_id}/role", json={"role": "admin"}, headers=viewer).status_code == 403
    assert api.put(f"/v1/users/{admin[0].id}/role", json={"role": "admin"}, headers=admin[1]).status_code == 403
    assert api.put(f"/v1/users/{admin[0].id}/disabled", headers=admin[1]).status_code == 409
    rejected = api.post(
        "/v1/users", headers=admin[1],
        json={"username": "attempted-admin", "role": "admin", "password": secrets.token_urlsafe(32)},
    )
    assert rejected.status_code == 422
    assert api.put(f"/v1/users/{user_id}/role", json={"role": "data_engineer"}, headers=admin[1]).status_code == 200
    assert api.get("/v1/auth/profile", headers=viewer).status_code == 401
    new_pair = _login(api, "normal-viewer", password, audience=Audience.DATASETS).json()
    assert api.get("/v1/auth/profile", headers=_bearer(new_pair)).status_code == 401
    verifier = AccessTokenVerifier.from_jwks(api.app.state.verifier.issuer, api.get("/.well-known/jwks.json").json())
    claims = verifier.verify(new_pair["access_token"], Audience.DATASETS)
    assert claims.permissions == {"datasets:read", "datasets:write"}
    roles = api.get("/v1/roles", headers=admin[1]).json()
    assert set(roles) == {role.value for role in Role}
    assert "models:publish" in roles["quality_manager"]
    assert "models:publish" not in roles["ml_engineer"]
    with pytest.raises(Conflict, match="already initialized"):
        api.app.state.authentication.bootstrap_admin("second-admin", secrets.token_urlsafe(32))


def test_concurrent_refresh_reuse_revokes_only_its_family(api, admin, pg_database):
    _, password = _create_user(api, admin)
    first = _login(api, "normal-viewer", password).json()
    other = _login(api, "normal-viewer", password).json()
    gate = Barrier(2, timeout=5)

    def rotate():
        gate.wait()
        return _refresh(api, first["refresh_token"])

    with ThreadPoolExecutor(max_workers=2) as pool:
        requests = [pool.submit(rotate) for _ in range(2)]
        responses = [future.result(timeout=15) for future in requests]
    assert sorted(response.status_code for response in responses) == [200, 401]
    rotated = next(response.json() for response in responses if response.status_code == 200)
    assert _refresh(api, rotated["refresh_token"]).status_code == 401
    assert api.get("/v1/auth/profile", headers=_bearer(rotated)).status_code == 401
    assert api.get("/v1/auth/profile", headers=_bearer(other)).status_code == 200
    with pg_database.engine.connect() as conn:
        digest = hashlib.sha256(first["refresh_token"].encode()).hexdigest()
        state = conn.execute(
            text("SELECT consumed_at IS NOT NULL FROM refresh_credentials WHERE fingerprint = :fingerprint"),
            {"fingerprint": digest},
        ).scalar_one()
        assert state
        query = text("SELECT count(*) FROM audit_events WHERE event = 'refresh_reuse_detected'")
        count = conn.execute(query).scalar_one()
        assert count == 1


def test_logout_manual_revocation_and_password_change(api, admin):
    _, original = _create_user(api, admin)
    current = _login(api, "normal-viewer", original).json()
    other = _login(api, "normal-viewer", original).json()
    listed = api.get("/v1/sessions", headers=_bearer(other)).json()
    assert len(listed) == 2
    assert api.delete(f"/v1/sessions/{uuid4()}", headers=_bearer(other)).status_code == 404
    assert api.delete(f"/v1/sessions/{listed[0]['id']}", headers=admin[1]).status_code == 404
    assert api.post("/v1/auth/logout", headers=_bearer(current)).status_code == 204
    assert _refresh(api, current["refresh_token"]).status_code == 401
    survivor = api.get("/v1/sessions", headers=_bearer(other)).json()
    prior_session = next(item["id"] for item in survivor if item["revoked_at"] is None)
    caller = _login(api, "normal-viewer", original).json()
    assert api.delete(f"/v1/sessions/{prior_session}", headers=_bearer(caller)).status_code == 204
    assert _refresh(api, other["refresh_token"]).status_code == 401
    replacement = secrets.token_urlsafe(32)
    result = api.put("/v1/auth/password", headers=_bearer(caller), json={
        "current_password": original, "new_password": replacement,
    })
    assert result.status_code == 204
    assert _refresh(api, caller["refresh_token"]).status_code == 401
    assert api.put("/v1/auth/password", headers=_bearer(caller), json={
        "current_password": replacement, "new_password": replacement,
    }).status_code == 401
    _login(api, "normal-viewer", original, status=401)
    _login(api, "normal-viewer", replacement)


def test_persistent_account_and_peer_rate_limits(api, admin, pg_database):
    _, password = _create_user(api, admin)
    for _ in range(3):
        _login(api, "normal-viewer", secrets.token_urlsafe(32), status=401)
    limited = _login(api, "normal-viewer", password, status=429)
    assert 1 <= int(limited.headers["Retry-After"]) <= 300
    for index in range(5):
        _login(api, f"unknown-{index}", password, status=401)
    _login(api, "unknown-last", password, status=429)
    with pg_database.engine.begin() as conn:
        conn.execute(text("UPDATE login_buckets SET expires_at = now() - interval '1 second'"))
    _login(api, "normal-viewer", password)


def test_technical_identity_is_audience_bound(api, admin):
    password = secrets.token_urlsafe(32)
    auth = api.app.state.authentication
    with pytest.raises(Forbidden):
        auth.provision_service("svc-broad", password, Audience.AUTH, ["users:manage"])
    account = auth.provision_service("svc-catalog", password, Audience.DATASETS, ["datasets:read"])
    request = {"client_id": account.username, "client_secret": password}
    response = api.post("/v1/auth/service-tokens", json=request)
    assert response.status_code == 200
    result = response.json()
    assert "refresh_token" not in result
    verifier = AccessTokenVerifier.from_jwks(api.app.state.verifier.issuer, api.get("/.well-known/jwks.json").json())
    identity = verifier.verify(result["access_token"], Audience.DATASETS)
    assert identity.kind is PrincipalType.SERVICE
    assert identity.subject == account.id
    assert identity.permissions == {"datasets:read"}
    assert identity.session_id is None
    assert api.get("/v1/users", headers=_bearer(result)).status_code == 401
    _login(api, account.username, password, status=401)
    assert api.put(f"/v1/users/{account.id}/role", headers=admin[1], json={"role": "admin"}).status_code == 404
    assert api.put(f"/v1/users/{account.id}/disabled", headers=admin[1]).status_code == 200
    assert api.post("/v1/auth/service-tokens", json=request).status_code == 401
    assert verifier.verify(result["access_token"], Audience.DATASETS) == identity


def test_vision_audience_preserves_existing_human_and_service_permissions(api, admin):
    _, password = _create_user(api, admin)
    verifier = AccessTokenVerifier.from_jwks(api.app.state.verifier.issuer, api.get("/.well-known/jwks.json").json())
    viewer = _login(api, "normal-viewer", password, audience=Audience.VISION).json()["access_token"]
    assert verifier.verify(viewer, Audience.VISION).permissions == {"inspections:read"}
    with pytest.raises(Unauthenticated):
        verifier.verify(viewer, Audience.INSPECTIONS)

    auth = api.app.state.authentication
    service_secret = secrets.token_urlsafe(32)
    with pytest.raises(Forbidden):
        auth.provision_service("svc-vision-overbroad", service_secret, Audience.VISION, ["datasets:read"])
    auth.provision_service("svc-vision-testing", service_secret, Audience.VISION, ["inspections:create"])
    result = api.post("/v1/auth/service-tokens", json={
        "client_id": "svc-vision-testing", "client_secret": service_secret,
    })
    assert result.status_code == 200
    assert verifier.verify(result.json()["access_token"], Audience.VISION).permissions == {"inspections:create"}


def test_health_openapi_validation_and_application_restart(settings):
    password = secrets.token_urlsafe(32)
    with TestClient(create_app(settings)) as first:
        assert first.get("/health/live").json() == {"status": "live"}
        assert first.get("/health/ready").json() == {"status": "ready"}
        body = first.get("/openapi.json").json()
        assert body == json.loads(Path("docs/openapi.json").read_text(encoding="utf-8"))
        assert {"401", "429"} <= set(body["paths"]["/v1/auth/login"]["post"]["responses"])
        assert {"401", "403"} <= set(body["paths"]["/v1/users"]["get"]["responses"])
        assert body["components"]["securitySchemes"]["HTTPBearer"]["bearerFormat"] == "JWT"
        redacted = first.post("/v1/auth/login", json={"username": "valid-user", "password": password, "role": "admin"})
        assert redacted.status_code == 422
        assert redacted.json() == {
            "error": {"code": "invalid_request", "message": "Request does not match the API schema"},
        }
        first.app.state.authentication.bootstrap_admin("initial-admin", password)
        pair = _login(first, "initial-admin", password).json()
    with TestClient(create_app(settings)) as second:
        assert second.get("/v1/auth/profile", headers=_bearer(pair)).status_code == 200
        refreshed = _refresh(second, pair["refresh_token"])
        assert refreshed.status_code == 200
        assert _refresh(second, pair["refresh_token"]).status_code == 401
        assert _refresh(second, refreshed.json()["refresh_token"]).status_code == 401
