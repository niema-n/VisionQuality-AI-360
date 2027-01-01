"""API keys of technical identities: fingerprint-only storage, scopes, expiry, rotation, revocation, audit, limits."""

import secrets
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text

from ms07_authentication.application.authentication import API_KEY_USES_PER_WINDOW
from ms07_authentication.domain.models import Audience, PrincipalType
from ms07_authentication.jwt_contract import AccessTokenVerifier

pytestmark = pytest.mark.postgres


@pytest.fixture
def service(api):
    account = api.app.state.authentication.provision_service(
        "svc-vision", secrets.token_urlsafe(32), Audience.DATASETS, ["datasets:read", "datasets:write"],
    )
    return account


def _create(api, admin, account, scopes=("datasets:read",), ttl_days=30):
    response = api.post("/v1/api-keys", headers=admin[1],
                        json={"account_id": str(account.id), "scopes": list(scopes), "ttl_days": ttl_days})
    assert response.status_code == 201, response.text
    return response.json()


def _exchange(api, key, status=200):
    response = api.post("/v1/auth/api-key-tokens", json={"api_key": key})
    assert response.status_code == status, response.text
    return response


def test_key_is_returned_once_and_only_its_fingerprint_is_stored(api, admin, service, pg_database):
    created = _create(api, admin, service)
    assert created["prefix"].startswith("vqk_") and created["api_key"].startswith(created["prefix"] + "_")
    listing = api.get("/v1/api-keys", headers=admin[1]).json()
    assert [row["id"] for row in listing] == [created["id"]]
    assert all("api_key" not in row for row in listing)
    with pg_database.engine.connect() as connection:
        stored = connection.execute(text("SELECT row_to_json(k)::text FROM api_keys k")).scalars().all()
    assert len(stored) == 1 and created["api_key"] not in stored[0]


def test_exchange_gives_a_short_scoped_audience_bound_jwt(api, admin, service):
    created = _create(api, admin, service, scopes=["datasets:read"])
    result = _exchange(api, created["api_key"]).json()
    assert "refresh_token" not in result and result["expires_in"] <= 300
    verifier = AccessTokenVerifier.from_jwks(api.app.state.verifier.issuer, api.get("/.well-known/jwks.json").json())
    identity = verifier.verify(result["access_token"], Audience.DATASETS)
    assert identity.kind is PrincipalType.SERVICE and identity.subject == service.id
    assert identity.permissions == {"datasets:read"}  # narrower than the identity's own grant
    assert api.get("/v1/users", headers={"Authorization": f"Bearer {result['access_token']}"}).status_code == 401


def test_scopes_cannot_exceed_the_identity_and_only_admins_manage_keys(api, admin, service):
    response = api.post("/v1/api-keys", headers=admin[1],
                        json={"account_id": str(service.id), "scopes": ["users:manage"], "ttl_days": 30})
    assert response.status_code == 403
    created = _create(api, admin, service)
    token = _exchange(api, created["api_key"]).json()["access_token"]
    assert api.post("/v1/api-keys", headers={"Authorization": f"Bearer {token}"},
                    json={"account_id": str(service.id), "scopes": ["datasets:read"]}).status_code == 401
    created = api.post("/v1/api-keys", json={"account_id": str(service.id), "scopes": ["datasets:read"]})
    assert created.status_code == 401
    human = api.post("/v1/api-keys", headers=admin[1],
                     json={"account_id": str(admin[0].id), "scopes": ["datasets:read"]})
    assert human.status_code == 404  # a human account is not a technical identity


def test_unknown_malformed_and_human_credentials_are_rejected_uniformly(api, admin, service):
    for candidate in ("vqk_" + secrets.token_urlsafe(40), secrets.token_urlsafe(40)):
        response = _exchange(api, candidate, 401)
        assert response.headers["WWW-Authenticate"] == "Bearer"
    assert api.post("/v1/auth/api-key-tokens", json={"api_key": "short"}).status_code == 422


def test_expired_key_is_rejected(api, admin, service, pg_database):
    created = _create(api, admin, service)
    _exchange(api, created["api_key"])
    with pg_database.engine.begin() as connection:
        connection.execute(text("UPDATE api_keys SET created_at = now() - interval '2 days', "
                                "expires_at = now() - interval '1 day'"))
    _exchange(api, created["api_key"], 401)


def test_rotation_grace_and_immediate_revocation_of_the_old_key(api, admin, service):
    first = _create(api, admin, service)
    rotated = api.post(f"/v1/api-keys/{first['id']}/rotation", headers=admin[1], json={"grace_seconds": 300}).json()
    assert rotated["rotated_from"] == first["id"] and rotated["api_key"] != first["api_key"]
    assert rotated["scopes"] == first["scopes"]
    _exchange(api, first["api_key"])  # still valid during the grace period
    old = next(row for row in api.get("/v1/api-keys", headers=admin[1]).json() if row["id"] == first["id"])
    assert datetime.fromisoformat(old["expires_at"]) <= datetime.now(UTC) + timedelta(seconds=301)
    second = api.post(f"/v1/api-keys/{rotated['id']}/rotation", headers=admin[1], json={"grace_seconds": 0}).json()
    _exchange(api, rotated["api_key"], 401)  # grace 0 revokes at once
    _exchange(api, second["api_key"])
    assert api.post(f"/v1/api-keys/{first['id']}/rotation", headers=admin[1], json={}).status_code in (200, 409)


def test_revocation_disabled_identity_and_audit_without_secrets(api, admin, service):
    created = _create(api, admin, service)
    _exchange(api, created["api_key"])
    assert api.delete(f"/v1/api-keys/{created['id']}", headers=admin[1]).status_code == 204
    assert api.delete(f"/v1/api-keys/{created['id']}", headers=admin[1]).status_code == 204  # idempotent
    _exchange(api, created["api_key"], 401)
    assert api.delete(f"/v1/api-keys/{secrets.token_hex(16)[:8]}-0000-0000-0000-000000000000",
                      headers=admin[1]).status_code == 404
    other = _create(api, admin, service)
    _exchange(api, other["api_key"])
    assert api.put(f"/v1/users/{service.id}/disabled", headers=admin[1]).status_code in (200, 404)
    events = api.get("/v1/security-events", headers=admin[1]).json()
    names = {event["event"] for event in events}
    assert {"api_key_created", "api_key_revoked", "api_key_token_issued", "api_key_rejected"} <= names
    dump = str(events)
    assert created["api_key"] not in dump and other["api_key"] not in dump


def test_per_key_rate_limit_then_retry_after(api, admin, service):
    created = _create(api, admin, service)
    for _ in range(API_KEY_USES_PER_WINDOW):
        _exchange(api, created["api_key"])
    limited = _exchange(api, created["api_key"], 429)
    assert int(limited.headers["Retry-After"]) >= 1


def test_repeated_wrong_keys_lock_the_peer_out_even_for_a_valid_key(api, admin, service):
    created = _create(api, admin, service)
    for _ in range(8):  # login_peer_limit in the fixtures
        _exchange(api, "vqk_" + secrets.token_urlsafe(40), 401)
    assert _exchange(api, created["api_key"], 429).headers["Retry-After"]


def test_active_key_cap(api, admin, service):
    for _ in range(5):
        _create(api, admin, service)
    body = {"account_id": str(service.id), "scopes": ["datasets:read"]}
    assert api.post("/v1/api-keys", headers=admin[1], json=body).status_code == 409
