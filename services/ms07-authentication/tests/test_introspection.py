"""Authoritative session checks against an isolated MS07 PostgreSQL database."""

import json
import secrets
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from vq360_jwt_contract import INTROSPECTION_CLIENT, INTROSPECTION_SCOPE, Audience

from ms07_authentication.api.app import create_app
from ms07_authentication.domain.errors import Forbidden
from ms07_authentication.domain.models import Role

pytestmark = pytest.mark.postgres


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def test_introspection_distinguishes_live_rights_and_inactive_sessions(api, admin, settings, pg_database):
    auth = api.app.state.authentication
    service_secret = secrets.token_urlsafe(48)
    auth.provision_service(INTROSPECTION_CLIENT, service_secret, Audience.MS03_INTROSPECTION, [INTROSPECTION_SCOPE])
    with pytest.raises(Forbidden):
        auth.provision_service("bad-service", service_secret, Audience.MS03_INTROSPECTION, [INTROSPECTION_SCOPE])
    credentials = {"client_id": INTROSPECTION_CLIENT, "client_secret": service_secret}
    assert api.post("/v1/auth/service-tokens", json=credentials).status_code == 401
    assert api.post("/v1/internal/service-tokens", json=credentials).status_code == 404

    password = secrets.token_urlsafe(32)
    user = api.post("/v1/users", json={"username": "test-writer", "password": password}, headers=admin[1]).json()
    profile = f"/v1/users/{user['id']}"
    assert api.put(f"{profile}/role", json={"role": Role.DATA_ENGINEER}, headers=admin[1]).status_code == 200
    login = {"username": "test-writer", "password": password, "audience": Audience.DATASETS}
    token = api.post("/v1/auth/login", json=login).json()["access_token"]
    session_admin = api.post("/v1/auth/login", json={**login, "audience": Audience.AUTH}).json()["access_token"]

    internal = create_app(settings.model_copy(update={"authority_listener": True}))
    with TestClient(internal, base_url="https://testserver") as client:
        spec = json.loads(Path("docs/introspection-openapi.json").read_text(encoding="utf-8"))
        assert client.get("/openapi.json").json() == spec
        exchange = client.post("/v1/internal/service-tokens", json=credentials).json()
        assert exchange["expires_in"] <= 60
        path = "/v1/internal/introspection"
        caller = bearer(exchange["access_token"])
        assert client.post(path, json={"token": token}, headers=bearer(session_admin)).status_code == 401
        assert client.post(path, json={"token": session_admin}, headers=caller).json() == {"active": False}
        assert client.post(path, json={"token": token}, headers=caller).json() == {
            "active": True, "write_allowed": True,
        }

        with pg_database.engine.begin() as connection:
            connection.execute(text(
                "DELETE FROM role_permissions WHERE role = 'data_engineer' AND permission = 'datasets:write'",
            ))
        try:
            assert client.post(path, json={"token": token}, headers=caller).json() == {
                "active": True, "write_allowed": False,
            }
        finally:
            with pg_database.engine.begin() as connection:
                connection.execute(text(
                    "INSERT INTO role_permissions VALUES ('data_engineer', 'datasets:write')",
                ))
        sessions = api.get("/v1/sessions", headers=bearer(session_admin)).json()
        sid = next(row["id"] for row in sessions if row["audience"] == Audience.DATASETS)
        assert api.delete(f"/v1/sessions/{sid}", headers=bearer(session_admin)).status_code == 204
        assert client.post(path, json={"token": token}, headers=caller).json() == {"active": False}

    with TestClient(internal) as plaintext:
        assert plaintext.post("/v1/internal/service-tokens", json=credentials).status_code == 403
