"""Write authorization is independent of the existing MS03 read authorization."""

import ssl
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from vq360_jwt_contract import Audience, InvalidAccessToken, Principal, PrincipalType

from ms03_data_engineering.api.app import create_app
from ms03_data_engineering.configuration.settings import Settings
from ms03_data_engineering.infrastructure.session_authority import AuthorityUnavailable, SessionAuthority

PATH = f"/api/v1/catalogue/mvtec_ad-bottle/versions/{'0' * 64}/publications"


@pytest.mark.parametrize(
    ("permissions", "decision", "expected"),
    [
        ({"datasets:read"}, (True, True), 403),
        ({"datasets:write"}, (True, False), 403),
        ({"datasets:write"}, (False, False), 401),
        ({"datasets:write"}, AuthorityUnavailable(), 503),
    ],
)
def test_authority_denial_precedes_publication(permissions, decision, expected):
    app = create_app(Settings(_env_file=None))
    principal = Principal(uuid4(), PrincipalType.USER, Audience.DATASETS, frozenset(permissions), uuid4())

    def check(_):
        if isinstance(decision, Exception):
            raise decision
        return decision

    app.state.auth_tokens = SimpleNamespace(verify=lambda _: principal)
    app.state.session_authority = SimpleNamespace(check=check)
    with TestClient(app, base_url="https://testserver") as client:
        assert client.post(PATH).status_code == 401
        assert client.post(PATH, headers={"Authorization": "Bearer fake"}).status_code == expected


def test_invalid_jwt_stops_before_authority():
    app = create_app(Settings(_env_file=None))

    def reject(_):
        raise InvalidAccessToken()

    app.state.auth_tokens = SimpleNamespace(verify=reject)
    app.state.session_authority = object()
    with TestClient(app, base_url="https://testserver") as client:
        response = client.post(PATH, headers={"Authorization": "Bearer fake"})
        assert response.status_code == 401
        assert response.headers["WWW-Authenticate"] == "Bearer"


def test_authority_requires_https():
    with pytest.raises(ValueError, match="configured HTTPS origin"):
        Settings(_env_file=None, authority_origin="http://ms07-authority:8443")


@pytest.mark.parametrize("decision", [{"active": 1}, {"active": True}, {"active": True, "write_allowed": "true"}])
def test_malformed_authoritative_decisions_are_unavailable(monkeypatch, tmp_path, decision):
    credential = tmp_path / "test-secret"
    credential.write_text("fixture", encoding="utf-8")
    monkeypatch.setattr(ssl, "create_default_context", lambda **_: ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT))
    client = SessionAuthority(Settings(
        _env_file=None, authority_origin="https://testserver", authority_secret_file=credential,
    ))
    responses = iter([{"access_token": "signed", "expires_in": 60, "token_type": "Bearer"}, decision])
    monkeypatch.setattr(client, "_post", lambda *args, **kwargs: next(responses))
    monkeypatch.setattr("ms03_data_engineering.infrastructure.session_authority.access_token_key_id", lambda _: "key")
    with pytest.raises(AuthorityUnavailable):
        client.check("user-token")
