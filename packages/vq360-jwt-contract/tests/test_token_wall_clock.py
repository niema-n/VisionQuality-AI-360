"""A reused service token must be judged on the wall clock the verifier uses, not on a monotonic timer alone."""

import base64
import json
import time

from vq360_jwt_contract import access_token_seconds_left


def token(exp):
    def part(value):
        return base64.urlsafe_b64encode(json.dumps(value).encode()).rstrip(b"=").decode()

    return f"{part({'alg': 'RS256'})}.{part({'exp': exp})}.sig"


def test_seconds_left_follows_the_exp_claim_on_the_wall_clock():
    assert 290 < access_token_seconds_left(token(time.time() + 300)) <= 300
    assert access_token_seconds_left(token(time.time() - 5)) == 0.0


def test_unreadable_tokens_count_as_expired():
    for bad in ("", "a", "a.b.c", "a.e30.c", token("later")):
        assert access_token_seconds_left(bad) == 0.0


def test_a_token_whose_wall_clock_life_ended_is_not_reused_even_if_the_monotonic_timer_says_so():
    # Observed under load: the wall clock ran ~8 % ahead of the monotonic one, so a 300 s token was dead after ~275 s
    # of monotonic time while its holder (timer: ttl - 5 s) still reused it.
    issued_wall = time.time() - 290  # 290 s of wall time have passed; the holder's monotonic timer shows only 270 s
    stale = token(issued_wall + 300)
    monotonic_says_valid = 270 < 295
    assert monotonic_says_valid and access_token_seconds_left(stale) < 20
