# ruff: noqa: E501
"""Live checks of MS03's SessionAuthority (service-bearer reuse) against a real MS07 authority.

Runs in a throw-away container of the MS03 image on the net4 services network (no secret value is printed):
  expiry and renewal, concurrent callers, user-session revocation with a cached bearer, disabling of the technical
  identity (residual window), re-enabling, and fail-closed behaviour (`--failclosed` after the authority is stopped).
"""

import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from threading import Thread

from ms03_data_engineering.configuration.settings import Settings
from ms03_data_engineering.infrastructure.session_authority import AuthorityUnavailable, SessionAuthority

API = "http://ms07-auth:8000"
RESULT: dict = {}


def authority() -> SessionAuthority:
    instance = SessionAuthority(
        Settings(
            _env_file=None,
            authority_origin="https://ms07-authority:8443",
            authority_ca_file=Path("/s/ca.pem"),
            authority_secret_file=Path("/s/ms03-service-secret"),
        )
    )
    instance.exchanges = 0
    original = instance._post

    def counting(path, body, **kwargs):
        if path == "service-tokens":
            instance.exchanges += 1
        return original(path, body, **kwargs)

    instance._post = counting
    return instance


def call(method, path, body=None, token=None):
    request = urllib.request.Request(
        API + path,
        method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Content-Type": "application/json", **({"Authorization": "Bearer " + token} if token else {})},
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            raw = response.read()
            return response.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as error:
        return error.code, None


def login(user, audience="vq360-ms07"):
    password = Path(f"/p/vq-{user}-password").read_text().strip()
    status, body = call(
        "POST", "/v1/auth/login", {"username": f"vq-{user}", "password": password, "audience": audience}
    )
    assert status == 200, (user, status)
    return body["access_token"]


def timed(function):
    started = time.perf_counter()
    try:
        value = function()
    except AuthorityUnavailable:
        value = "unavailable"
    return value, round(1000 * (time.perf_counter() - started))


def main() -> int:
    if "--failclosed" in sys.argv:
        client = authority()
        try:
            client.check("any-user-token")
            print(json.dumps({"fail_closed": False}))
            return 1
        except AuthorityUnavailable:
            print(
                json.dumps(
                    {"fail_closed": True, "note": "authority unreachable -> AuthorityUnavailable (publication refused)"}
                )
            )
            return 0
    client = authority()
    token = login("data", "vq360-ms03")
    first, t1 = timed(lambda: client.check(token))
    second, t2 = timed(lambda: client.check(token))
    RESULT["reuse"] = {"first_ms": t1, "second_ms": t2, "first": first, "exchanges": client.exchanges}

    # concurrent callers
    fresh = authority()
    threads = [Thread(target=fresh.check, args=(token,)) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    RESULT["concurrent_8_callers"] = {"exchanges": fresh.exchanges}

    # revocation of the user session with a cached service bearer
    import base64

    own = login("data")
    session_token = login("data", "vq360-ms03")
    payload = json.loads(base64.urlsafe_b64decode(session_token.split(".")[1] + "=="))
    session_id = payload.get("sid") or payload.get("session_id") or payload.get("jti")
    before, _ = timed(lambda: client.check(session_token))
    status, _ = call("DELETE", f"/v1/sessions/{session_id}", token=own)
    after, ms = timed(lambda: client.check(session_token))
    RESULT["user_session_revocation"] = {
        "before": before,
        "delete_session_status": status,
        "after": after,
        "after_ms": ms,
        "bearer_exchanges": client.exchanges,
        "claim_keys": sorted(payload)[:8],
    }

    # expiry / renewal over a bearer lifetime
    live = login("data", "vq360-ms03")
    renewal = authority()
    started = time.time()
    while time.time() - started < 66:
        renewal.check(live)
        time.sleep(2)
    RESULT["renewal_over_66s"] = {"exchanges": renewal.exchanges, "expected": 2}

    # disabling the technical identity: residual window with a cached bearer
    admin = login("admin")
    status, users = call("GET", "/v1/users", token=admin)
    rows = users if isinstance(users, list) else users.get("items", users.get("users", []))
    target = next((u for u in rows if u.get("username") == "svc-ms03-publication"), None)
    RESULT["technical_identity_found"] = bool(target)
    if target:
        cached = authority()
        live2 = login("data", "vq360-ms03")
        cached.check(live2)
        status, _ = call("PUT", f"/v1/users/{target['id']}/disabled", token=admin)
        disabled_at = time.time()
        RESULT["disable_status"] = status
        new_instance = authority()
        new_result, _ = timed(lambda: new_instance.check(live2))
        window = None
        for _ in range(75):
            try:
                cached.check(live2)
            except AuthorityUnavailable:
                window = round(time.time() - disabled_at, 1)
                break
            time.sleep(1)
        RESULT["disabled_identity"] = {
            "fresh_exchange_after_disable": new_result,
            "cached_bearer_still_accepted_for_s": window if window is not None else ">75",
        }
        status, _ = call("PUT", f"/v1/users/{target['id']}/enabled", token=admin)
        RESULT["reenable_status"] = status
        again, _ = timed(lambda: authority().check(live2))
        RESULT["after_reenable"] = again
    print(json.dumps(RESULT, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
