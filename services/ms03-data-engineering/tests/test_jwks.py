"""Offline tests for cache lifetime, controlled refreshes and failure handling."""

import json
from http.client import IncompleteRead
from io import BytesIO

import pytest
from vq360_jwt_contract import InvalidAccessToken

from ms03_data_engineering.infrastructure import jwks

ISSUER = "http://127.0.0.1:8107"
URL = "https://internal-ms07.example.test/.well-known/jwks.json"


@pytest.fixture
def cache(monkeypatch, issuers):
    clock = [100.0]
    calls = []
    payload = [{"keys": [issuers[0].jwk]}]
    verifier = jwks.JwksCache(ISSUER, URL)

    def open_url(request, *, timeout):
        calls.append((request.full_url, timeout))
        result = payload[0]
        if isinstance(result, Exception):
            raise result
        return BytesIO(result if isinstance(result, bytes) else json.dumps(result).encode())

    monkeypatch.setattr(jwks, "monotonic", lambda: clock[0])
    monkeypatch.setattr(verifier._opener, "open", open_url)
    return verifier, clock, calls, payload


def test_unknown_kid_has_one_controlled_refresh_and_accepts_rotation(cache, issuers):
    verifier, clock, calls, payload = cache
    original = issuers[0].token()
    rotated = issuers[1].token()
    assert verifier.verify(original).permissions == {"datasets:read"}
    for _ in range(3):
        with pytest.raises(InvalidAccessToken):
            verifier.verify(rotated)
    assert calls == [(URL, jwks.NETWORK_TIMEOUT)]
    clock[0] += jwks.REFRESH_INTERVAL
    payload[0] = {"keys": [issuer.jwk for issuer in issuers]}
    assert verifier.verify(rotated).permissions == {"datasets:read"}
    assert len(calls) == 2
    assert verifier.verify(original).permissions == {"datasets:read"}


def test_failed_refresh_preserves_only_unexpired_keys_and_recovers(cache, issuers):
    verifier, clock, calls, payload = cache
    token = issuers[0].token()
    verifier.verify(token)
    payload[0] = TimeoutError()
    clock[0] += jwks.CACHE_TTL - 1
    with pytest.raises(InvalidAccessToken):
        verifier.verify(issuers[1].token())
    verifier.verify(token)
    clock[0] += 1
    with pytest.raises(InvalidAccessToken):
        verifier.verify(token)
    assert len(calls) == 2
    clock[0] += jwks.REFRESH_INTERVAL
    with pytest.raises(InvalidAccessToken):
        verifier.verify(token)
    assert len(calls) == 3
    payload[0] = {"keys": [issuers[0].jwk]}
    clock[0] += jwks.REFRESH_INTERVAL
    verifier.verify(token)
    assert len(calls) == 4


@pytest.mark.parametrize(
    "payload", [TimeoutError(), IncompleteRead(b""), b"{", b" " * (jwks.MAX_JWKS_BYTES + 1), {"keys": []}],
)
def test_cold_cache_fails_closed(cache, issuers, payload):
    verifier, _, calls, contents = cache
    contents[0] = payload
    with pytest.raises(InvalidAccessToken):
        verifier.verify(issuers[0].token())
    assert calls == [(URL, jwks.NETWORK_TIMEOUT)]


def test_key_url_in_token_never_triggers_network(cache, issuers):
    verifier, _, calls, _ = cache
    token = issuers[0].token(headers={"jku": "https://unexpected.example.test/keys"})
    with pytest.raises(InvalidAccessToken):
        verifier.verify(token)
    assert calls == []
