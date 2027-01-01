"""A transient JWKS refresh failure must not refuse requests while the previous key set is within its lifetime."""

import pytest
import vq360_jwt_contract.jwks as jwks
from vq360_jwt_contract import InvalidAccessToken


class Keys:
    def has_key(self, kid):
        return True

    def verify(self, token, audience):
        return "principal"


class Verifier(jwks.TokenVerifier):
    def __init__(self, schedule):
        super().__init__("issuer", "http://jwks.invalid/jwks.json", "vq360-ms02")
        self.schedule, self.fetches = schedule, 0

    def _fetch(self):
        self.fetches += 1
        if not self.schedule(self.clock()):
            raise OSError("timed out")
        return Keys()


@pytest.fixture
def clock(monkeypatch):
    now = {"t": 1000.0}
    monkeypatch.setattr(jwks, "monotonic", lambda: now["t"])
    monkeypatch.setattr(jwks, "access_token_key_id", lambda token: "k1")
    return now


def test_transient_failure_at_the_cache_boundary_does_not_refuse_requests(clock):
    # Fetches succeed except in a 3 s window after the first key set expires (a 2 s timeout under load).
    start = clock["t"]
    verifier = Verifier(lambda t: not start + jwks.CACHE_SECONDS <= t < start + jwks.CACHE_SECONDS + 3)
    verifier.clock = lambda: clock["t"]
    refused = 0
    for second in range(0, 2 * jwks.CACHE_SECONDS):
        clock["t"] = start + second
        try:
            assert verifier.verify("token") == "principal"
        except InvalidAccessToken:
            refused += 1
    assert refused == 0


def test_a_key_set_is_never_used_beyond_its_lifetime(clock):
    start = clock["t"]
    verifier = Verifier(lambda t: t < start + 1)  # only the very first fetch works
    verifier.clock = lambda: clock["t"]
    clock["t"] = start
    assert verifier.verify("token") == "principal"
    clock["t"] = start + jwks.CACHE_SECONDS - 1
    assert verifier.verify("token") == "principal"
    clock["t"] = start + jwks.CACHE_SECONDS + 1
    with pytest.raises(InvalidAccessToken):
        verifier.verify("token")


def test_retries_are_rate_limited(clock):
    start = clock["t"]
    verifier = Verifier(lambda t: t < start + 1)
    verifier.clock = lambda: clock["t"]
    clock["t"] = start
    verifier.verify("token")
    before = verifier.fetches
    for step in range(0, 40):
        clock["t"] = start + 30 + step * 0.1  # 4 s of requests right after the pre-refresh point
        verifier.verify("token")
    assert verifier.fetches - before <= 2
