"""The service bearer is reused briefly; session decisions are never cached."""

import base64
import json
import time
from pathlib import Path

import pytest
import vq360_jwt_contract.authority as authority
from vq360_jwt_contract.authority import AuthorityError, SessionAuthority


def fake_bearer(serial, lifetime=3600):
    header = base64.urlsafe_b64encode(json.dumps({"alg": "RS256", "kid": "k1", "typ": "JWT"}).encode()).rstrip(b"=")
    payload = base64.urlsafe_b64encode(json.dumps({"exp": time.time() + lifetime, "n": serial}).encode()).rstrip(b"=")
    return (header + b"." + payload + b".sig").decode()


@pytest.fixture
def client(tmp_path, monkeypatch):
    (tmp_path / "ca.pem").write_text("", encoding="utf-8")
    secret = tmp_path / "secret"
    secret.write_text("s", encoding="utf-8")
    monkeypatch.setattr(
        authority.ssl, "create_default_context", lambda cafile=None: type("C", (), {"minimum_version": None})()
    )
    monkeypatch.setattr(authority, "access_token_key_id", lambda token: "k1")
    instance = SessionAuthority(
        "https://ms07-authority:8443", Path(tmp_path / "ca.pem"), secret, "svc", "inspection-introspection"
    )
    calls = []

    def post(path, body, bearer=None):
        calls.append((path, bearer))
        if path == "service-tokens":
            return {
                "access_token": fake_bearer(sum(1 for p, _ in calls if p == "service-tokens"), 60),
                "expires_in": 60,
                "token_type": "Bearer",
            }
        return {"active": True, "write_allowed": True}

    instance._post = post
    instance.calls = calls
    return instance


def test_one_exchange_serves_many_decisions_but_every_decision_is_asked(client):
    for _ in range(5):
        client.require("user-token", "inspections:create")
    assert [path for path, _ in client.calls].count("service-tokens") == 1
    assert [path for path, _ in client.calls].count("inspection-introspection") == 5


def test_bearer_is_renewed_before_it_expires(client, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(authority, "monotonic", lambda: now[0])
    client.require("t", "p")
    now[0] += 49  # 60 s lifetime minus a 10 s margin
    client.require("t", "p")
    now[0] += 2
    client.require("t", "p")
    assert [path for path, _ in client.calls].count("service-tokens") == 2


def test_failed_decision_forgets_the_bearer(client):
    original = client._post

    def failing(path, body, bearer=None):
        if path == "inspection-introspection" and failing.fail:
            raise AuthorityError("session_authority_unavailable", 503)
        return original(path, body, bearer)

    failing.fail = True
    client._post = failing
    with pytest.raises(AuthorityError):
        client.require("t", "p")
    failing.fail = False
    client.require("t", "p")
    assert [path for path, _ in client.calls].count("service-tokens") == 2


def test_revoked_session_is_refused_immediately(client):
    client.require("t", "p")
    base = client._post
    client._post = lambda path, body, bearer=None: (
        {"active": False} if path != "service-tokens" else base(path, body, bearer)
    )
    with pytest.raises(AuthorityError) as error:
        client.require("t", "p")
    assert error.value.code == "inactive_session"
