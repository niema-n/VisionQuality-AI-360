"""Helpers for scripts that run inside the net4 gateway network namespace (never prints secrets)."""

import json
import ssl
import urllib.error
import urllib.request
from pathlib import Path

GATEWAY = "https://127.0.0.1:8443"
SECRETS = Path("/s/secrets")
CONTEXT = ssl.create_default_context(cafile="/s/ca.pem")


def call(method, path, body=None, token=None, headers=None, raw=None, timeout=180):
    data = raw if raw is not None else (None if body is None else json.dumps(body).encode())
    request = urllib.request.Request(
        GATEWAY + path,
        method=method,
        data=data,
        headers={
            **({"Content-Type": "application/json"} if raw is None else {}),
            **(headers or {}),
            **({"Authorization": "Bearer " + token} if token else {}),
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout, context=CONTEXT) as response:
            payload = response.read()
            return (
                response.status,
                (json.loads(payload) if payload[:1] in b"[{" and payload else payload),
                response.headers,
            )
    except urllib.error.HTTPError as error:
        payload = error.read()
        return error.code, (json.loads(payload) if payload[:1] in b"[{" and payload else payload), error.headers


def login(user, service="ms07"):
    password = (SECRETS / f"vq-{user}-password").read_text().strip()
    status, pair, _ = call(
        "POST", "/ms07/v1/auth/login", {"username": f"vq-{user}", "password": password, "audience": f"vq360-{service}"}
    )
    assert status == 200, f"login {user}/{service} -> {status}"
    return pair["access_token"]
