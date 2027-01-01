"""Exercise the essential portal journeys of the isolated stack through its HTTPS gateway.

Run inside a container that shares the gateway network namespace (see l15c_stack.py verify), so that the
gateway certificate for 127.0.0.1:8443 matches. It replays what the portal does: one login per audience
(src/api.ts), profile, refresh rotation, data reads on MS01-MS05, assistant consultations and revocation.
Passwords are read from mounted files and never printed. Exit status 0 only if every journey passes.
"""

from __future__ import annotations

import json
import ssl
import sys
import urllib.error
import urllib.request
from pathlib import Path

GATEWAY = "https://127.0.0.1:8443"
SECRETS = Path("/s/secrets")
CONTEXT = ssl.create_default_context(cafile="/s/ca.pem")
SCOPES = {
    "ms01": "inspections:",
    "ms02": "inspections:",
    "ms03": "datasets:",
    "ms04": "models:",
    "ms05": "quality:",
    "ms06": "diagnostics:",
}
READS = {
    "ms01": "/ms01/v1/inspections",
    "ms02": "/ms02/v1/models",
    "ms03": "/ms03/api/v1/datasets",
    "ms04": "/ms04/v1/models",
    "ms05": "/ms05/v1/kpis",
}
RESULTS: dict[str, dict] = {}


def call(method, path, body=None, token=None, headers=None):
    request = urllib.request.Request(
        GATEWAY + path,
        method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={
            "Content-Type": "application/json",
            **(headers or {}),
            **({"Authorization": "Bearer " + token} if token else {}),
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=120, context=CONTEXT) as response:
            raw = response.read()
            return response.status, (json.loads(raw) if raw[:1] in b"[{" and raw else raw), response.headers
    except urllib.error.HTTPError as error:
        raw = error.read()
        return error.code, (json.loads(raw) if raw[:1] in b"[{" and raw else raw), error.headers


def journey(name):
    def wrap(function):
        if "--counts" in sys.argv or "--marker" in sys.argv:
            return function  # counting mode must not run journeys (they create and revoke sessions)
        try:
            RESULTS[name] = {"pass": True, "detail": function()}
        except Exception as error:  # noqa: BLE001 - a journey failure must be reported, not raised
            RESULTS[name] = {"pass": False, "detail": f"{type(error).__name__}: {error}"}
        return function

    return wrap


def login(user, service="ms07"):
    password = (SECRETS / f"vq-{user}-password").read_text().strip()
    status, pair, _ = call(
        "POST", "/ms07/v1/auth/login", {"username": f"vq-{user}", "password": password, "audience": f"vq360-{service}"}
    )
    assert status == 200, f"login {user}/{service} -> {status}"
    return pair


def portal_session(user):
    """Mirror Client.login in src/api.ts: ms07 session, profile, then one token per permitted service."""
    base = login(user)
    status, profile, _ = call("GET", "/ms07/v1/auth/profile", token=base["access_token"])
    assert status == 200
    tokens = {"ms07": base}
    for service, prefix in SCOPES.items():
        if any(permission.startswith(prefix) for permission in profile["permissions"]):
            tokens[service] = login(user, service)
    return profile, tokens


@journey("portal_static")
def _():
    status, page, _ = call("GET", "/")
    assert status == 200 and b'<div id="root"' in page.replace(b"'", b'"'), "root page"
    status, config, _ = call("GET", "/runtime-config.json")
    assert status == 200 and {"image", "live"} <= set(config), "runtime config"
    assert call("GET", "/health/live")[0] == 200
    return "page, runtime-config and health served"


@journey("anonymous_requests_are_refused")
def _():
    refused = {service: call("GET", path)[0] for service, path in READS.items()}
    refused["ms06"] = call("GET", "/ms06/v1/conversations")[0]
    assert set(refused.values()) == {401}, refused
    return refused


@journey("role_logins_and_service_scopes")
def _():
    scopes = {}
    for user in ("viewer", "operator", "quality", "data", "ml", "admin"):
        profile, tokens = portal_session(user)
        scopes[user] = sorted(tokens)
        assert profile["account"]["username"] == f"vq-{user}"
    assert "ms06" not in scopes["viewer"], "viewer must not obtain an assistant token"
    return scopes


@journey("data_reads_with_own_audience")
def _():
    _, tokens = portal_session("quality")
    _, data_tokens = portal_session("data")
    seen = {}
    for service, path in READS.items():
        token = (data_tokens if service == "ms03" else tokens)[service]["access_token"]
        status, body, _ = call("GET", path, token=token)
        assert status == 200, f"{service} {path} -> {status}"
        seen[service] = len(body) if isinstance(body, (list, dict)) else 0
    return seen


@journey("wrong_audience_token_is_rejected")
def _():
    _, tokens = portal_session("quality")
    status, _, _ = call("GET", READS["ms04"], token=tokens["ms05"]["access_token"])
    assert status == 401, status
    return "ms05 token refused by ms04"


@journey("refresh_rotation_and_reuse_detection")
def _():
    pair = login("quality")
    status, rotated, _ = call("POST", "/ms07/v1/auth/refresh", {"refresh_token": pair["refresh_token"]})
    assert status == 200 and rotated["refresh_token"] != pair["refresh_token"], status
    reuse, _, _ = call("POST", "/ms07/v1/auth/refresh", {"refresh_token": pair["refresh_token"]})
    assert reuse == 401, f"reused refresh token -> {reuse}"
    return "rotated; the used token is refused"


@journey("assistant_consults_ms04_and_ms01_through_the_model")
def _():
    _, tokens = portal_session("quality")
    header = {
        "X-ms04-Authorization": "Bearer " + tokens["ms04"]["access_token"],
        "X-ms01-Authorization": "Bearer " + tokens["ms01"]["access_token"],
    }
    token = tokens["ms06"]["access_token"]
    status, conversation, _ = call("POST", "/ms06/v1/conversations", {"title": "stack verification"}, token)
    assert status == 201
    status, answer, _ = call(
        "POST",
        f"/ms06/v1/conversations/{conversation['id']}/turns",
        {"message": "Liste les versions de modèles du registre MS04 et les inspections récentes."},
        token,
        header,
    )
    assert status == 201 and answer["status"] == "evidence", answer
    services = sorted({source["service"] for source in answer["sources"]})
    assert services == ["ms01", "ms04"], services
    call("DELETE", f"/ms06/v1/conversations/{conversation['id']}", token=token)
    return {"sources": services}


@journey("assistant_abstains_without_delegation_and_viewer_cannot_write")
def _():
    _, tokens = portal_session("quality")
    token = tokens["ms06"]["access_token"]
    _, conversation, _ = call("POST", "/ms06/v1/conversations", {"title": "abstain"}, token)
    status, answer, _ = call(
        "POST", f"/ms06/v1/conversations/{conversation['id']}/turns", {"message": "Liste les modèles"}, token
    )
    assert status == 201 and answer["status"] == "abstention", answer
    call("DELETE", f"/ms06/v1/conversations/{conversation['id']}", token=token)
    viewer = login("viewer", "ms06")
    status, _, _ = call("POST", "/ms06/v1/conversations", {"title": "no"}, viewer["access_token"])
    assert status == 403, status
    return "abstention without grants; viewer write -> 403"


@journey("logout_revokes_the_session")
def _():
    pair = login("operator")
    assert call("POST", "/ms07/v1/auth/logout", token=pair["access_token"])[0] == 204
    status, _, _ = call("GET", "/ms07/v1/auth/profile", token=pair["access_token"])
    assert status == 401, f"profile after logout -> {status}"
    return "token refused after logout"


def record_counts(marker: bool = False) -> dict:
    """Counts of persistent records read through the gateway; with marker, first store a conversation in MS06."""
    _, tokens = portal_session("quality")
    _, data_tokens = portal_session("data")
    _, admin_tokens = portal_session("admin")
    out: dict = {}
    if marker:
        token = tokens["ms06"]["access_token"]
        title = "cold-start marker"
        existing = call("GET", "/ms06/v1/conversations", token=token)[1]
        if not any(c["title"] == title for c in existing):
            call("POST", "/ms06/v1/conversations", {"title": title}, token)
        out["marker"] = title
    for service, path in READS.items():
        token = (data_tokens if service == "ms03" else tokens)[service]["access_token"]
        body = call("GET", path, token=token)[1]
        out[service] = len(body) if isinstance(body, (list, dict)) else -1
    out["ms06_conversations"] = len(call("GET", "/ms06/v1/conversations", token=tokens["ms06"]["access_token"])[1])
    out["ms07_users"] = len(call("GET", "/ms07/v1/users?limit=100", token=admin_tokens["ms07"]["access_token"])[1])
    return out


if __name__ == "__main__" and ("--counts" in sys.argv or "--marker" in sys.argv):
    print(json.dumps(record_counts("--marker" in sys.argv)))
    sys.exit(0)

if __name__ == "__main__":
    print(json.dumps(RESULTS, indent=1))
    sys.exit(0 if all(entry["pass"] for entry in RESULTS.values()) else 1)
