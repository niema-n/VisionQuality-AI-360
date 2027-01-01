"""MS03 reuses its short-lived service bearer; user-session decisions are never cached; failures stay fail-closed."""

import ssl
from threading import Thread

import pytest

from ms03_data_engineering.configuration.settings import Settings
from ms03_data_engineering.infrastructure import session_authority as module
from ms03_data_engineering.infrastructure.session_authority import AuthorityUnavailable, SessionAuthority


@pytest.fixture
def client(monkeypatch, tmp_path):
    credential = tmp_path / "secret"
    credential.write_text("fixture", encoding="utf-8")
    monkeypatch.setattr(ssl, "create_default_context", lambda **_: ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT))
    monkeypatch.setattr(module, "access_token_key_id", lambda _: "key")
    monkeypatch.setattr(module, "access_token_seconds_left", lambda _: 1e9)  # wall-clock life is tested in the contract
    instance = SessionAuthority(Settings(_env_file=None, authority_origin="https://testserver", authority_secret_file=credential))
    instance.calls, instance.decision = [], {"active": True, "write_allowed": True}

    def post(path, body, *, bearer=None):
        instance.calls.append((path, bearer))
        if path == "service-tokens":
            count = sum(1 for p, _ in instance.calls if p == "service-tokens")
            return {"access_token": f"bearer-{count}", "expires_in": 60, "token_type": "Bearer"}
        return dict(instance.decision)

    instance._post = post
    return instance


def count(client, path):
    return sum(1 for p, _ in client.calls if p == path)


def test_one_exchange_serves_many_decisions_each_asked_live(client):
    for _ in range(4):
        assert client.check("user") == (True, True)
    assert count(client, "service-tokens") == 1 and count(client, "introspection") == 4


def test_bearer_renewed_before_expiry(client, monkeypatch):
    now = [100.0]
    monkeypatch.setattr(module, "monotonic", lambda: now[0])
    client.check("u")
    now[0] += 49
    client.check("u")
    now[0] += 2
    client.check("u")
    assert count(client, "service-tokens") == 2
    assert client.calls[-1][1] == "bearer-2"


def test_revocation_is_immediate_even_with_a_cached_bearer(client):
    assert client.check("u") == (True, True)
    client.decision = {"active": False}
    assert client.check("u") == (False, False)
    assert count(client, "service-tokens") == 1


def test_failure_is_fail_closed_and_forgets_the_bearer(client):
    original = client._post

    def failing(path, body, *, bearer=None):
        if path == "introspection":
            raise AuthorityUnavailable()
        return original(path, body, bearer=bearer)

    client._post = failing
    with pytest.raises(AuthorityUnavailable):
        client.check("u")
    client._post = original
    client.check("u")
    assert count(client, "service-tokens") == 2


def test_overlong_lifetime_or_wrong_type_is_rejected(client):
    original = client._post
    long_lived = {"access_token": "x", "expires_in": 3600, "token_type": "Bearer"}
    client._post = lambda path, body, *, bearer=None: long_lived if path == "service-tokens" else original(path, body, bearer=bearer)
    with pytest.raises(AuthorityUnavailable):
        client.check("u")


def test_concurrent_callers_exchange_once(client):
    threads = [Thread(target=client.check, args=("u",)) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert count(client, "service-tokens") == 1 and count(client, "introspection") == 8
