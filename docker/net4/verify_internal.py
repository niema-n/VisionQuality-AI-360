"""MS02's real resolution path: svc-ms02-registry token from MS07, then MS04 resolution and weight download.

Runs on the net4 services network (no gateway). Compares the downloaded weights with the frozen L08 manifest.
"""

import hashlib
import json
import sys
import urllib.error
import urllib.request

FROZEN = json.load(open("/ev/ms02-l09/models/frozen-l08.json"))
SHA = {
    r["request"]["product"]: r["artifact_sha256"]["model.pt"]["sha256"]
    for r in FROZEN["runs"]
    if r["request"]["model"] == "patchcore"
}


def call(method, url, body=None, token=None):
    request = urllib.request.Request(
        url,
        method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Content-Type": "application/json", **({"Authorization": "Bearer " + token} if token else {})},
    )
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            raw = response.read()
            return response.status, raw, response.headers
    except urllib.error.HTTPError as error:
        return error.code, error.read(), error.headers


secret = open("/s/secrets/svc-ms02-registry").read().strip()
status, raw, _ = call(
    "POST", "http://ms07-auth:8000/v1/auth/service-tokens", {"client_id": "svc-ms02-registry", "client_secret": secret}
)
assert status == 200, f"service token {status}"
token = json.loads(raw)["access_token"]
results = {}
for product in ("bottle", "metal_nut", "screw"):
    status, raw, _ = call("GET", f"http://ms04-registry:8000/v1/resolution/experimental/{product}", token=token)
    row = {"resolution": status}
    if status == 200:
        body = json.loads(raw)
        target = body.get("target") or {}
        row["body"] = json.dumps(body)[:260]
        model_id = target.get("id") or target.get("model_id")
        row["fields"] = sorted(body)[:12]
        status, data, headers = call("GET", f"http://ms04-registry:8000/v1/models/{model_id}/weights", token=token)
        digest = hashlib.sha256(data).hexdigest()
        if status != 200:
            row["weights_body"] = data[:160].decode("utf-8", "replace")
        row.update(
            weights=status,
            bytes=len(data),
            sha256_matches_frozen=digest == SHA[product],
            header_sha=(headers.get("X-Model-SHA256") or "")[:12],
        )
    else:
        row["body"] = raw[:150].decode("utf-8", "replace")
    results[product] = row
print(json.dumps(results, indent=1))
sys.exit(
    0 if results["bottle"].get("sha256_matches_frozen") and results["metal_nut"].get("sha256_matches_frozen") else 1
)
