# ruff: noqa: E501
"""Qualify the first HTTPS publication of a Gold release by MS03, from an EMPTY catalogue, in the kind cluster (DEP.3B.2B).

Real MS07 tokens, strict TLS (the session CA is read from the cluster Secret, the publisher certificate is valid for
`localhost`, so the client reaches it through `kubectl port-forward`), no credential printed. Checks: empty catalogue,
401 / 403 / wrong audience / tampered token, first transfer (objects uploaded), idempotent second call (same operation, nothing
uploaded), catalogue, lineage Gold -> Silver, RBAC on the catalogue, and persistence after the database and the object store restart.

  python deploy/k8s/scripts/qualify_publication.py [--output docs/refactoring/dep3b2b/publication.json] [--password-file FILE]
"""

from __future__ import annotations

import argparse
import base64
import json
import secrets
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
NS = "vq360"
DATASET = "synthetic-disc"
GOLD = "5a0c219f1b27671370f5073bb6646784ab7197d85f014740ed699686b182077b"
SILVER_PREFIX = "99a94932"
FORWARDS = {18000: ("ms07-auth", 8000), 18001: ("ms03-catalogue", 8000), 18443: ("ms03-publisher", 8443)}


def kubectl(context: str, *args: str, stdin: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(["kubectl", "--context", context, "-n", NS, *args], input=stdin, capture_output=True, text=True)


def call(url: str, method: str = "GET", body=None, token: str | None = None, cafile: str | None = None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    request = urllib.request.Request(url, method=method, headers=headers, data=json.dumps(body).encode() if body is not None else None)
    context = ssl.create_default_context(cafile=cafile) if cafile else None
    try:
        with urllib.request.urlopen(request, timeout=120, context=context) as response:
            raw = response.read()
            return response.status, json.loads(raw) if raw[:1] in (b"{", b"[") else None
    except urllib.error.HTTPError as error:
        return error.code, None
    except Exception as error:  # noqa: BLE001
        return 0, str(error)[:120]


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--context", default="kind-vq360")
    parser.add_argument("--output", default=str(REPO / "docs/refactoring/dep3b2b/publication.json"))
    parser.add_argument("--password-file")
    args = parser.parse_args(argv)
    results: list[dict] = []

    def record(name: str, ok: bool, detail: str = "") -> bool:
        results.append({"check": name, "ok": bool(ok), "detail": detail})
        print(("PASS " if ok else "FAIL ") + name + (f" :: {detail}" if detail else ""), flush=True)
        return bool(ok)

    ca = Path(args.output).parent / ".session-ca.pem"
    ca.parent.mkdir(parents=True, exist_ok=True)
    secret = kubectl(args.context, "get", "secret", "ms07-session-tls", "-o", "jsonpath={.data.ca\\.pem}").stdout
    ca.write_bytes(base64.b64decode(secret))
    forwards = [subprocess.Popen(["kubectl", "--context", args.context, "-n", NS, "port-forward", f"svc/{svc}", f"{local}:{port}"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) for local, (svc, port) in FORWARDS.items()]
    try:
        time.sleep(5)
        pw_file = Path(args.password_file) if args.password_file else None
        if pw_file and pw_file.exists():
            passwords = json.loads(pw_file.read_text(encoding="utf-8"))
        else:
            passwords = {"admin": secrets.token_urlsafe(24), "data": secrets.token_urlsafe(24), "viewer": secrets.token_urlsafe(24)}
            if pw_file:
                pw_file.write_text(json.dumps(passwords), encoding="utf-8")
        plan = {"admin": {"username": "vq-admin", "password": passwords["admin"]},
                "users": [{"username": "vq-data", "role": "data_engineer", "password": passwords["data"]},
                          {"username": "vq-viewer", "role": "viewer", "password": passwords["viewer"]}]}
        script = base64.b64encode((REPO / "services/visionquality-frontend/deploy/provision_identity.py").read_bytes()).decode("ascii")
        pod = kubectl(args.context, "get", "pod", "-l", "app=ms07-api", "-o", "jsonpath={.items[0].metadata.name}").stdout.strip()
        done = kubectl(args.context, "exec", "-i", pod, "--", "python", "-c", "import base64,sys; exec(base64.b64decode(sys.argv[1]))", script, stdin=json.dumps(plan))
        record("accounts provisioned", done.returncode == 0, "values not printed")

        def login(user: str, audience: str = "vq360-ms03"):
            status, body = call("http://127.0.0.1:18000/v1/auth/login", "POST", {"username": f"vq-{user}", "password": passwords[user], "audience": audience})
            return (body or {}).get("access_token") if status == 200 else None

        data, viewer, other = login("data"), login("viewer"), login("data", "vq360-ms02")
        record("MS07 logins (data engineer, viewer, other audience)", bool(data and viewer and other))
        catalogue = "http://127.0.0.1:18001/api/v1/catalogue"
        status, body = call(catalogue, token=data)
        record("catalogue empty before the first publication", status == 200 and body == [], f"{status} {body}")
        publish = f"https://127.0.0.1:18443/api/v1/catalogue/{DATASET}/versions/{GOLD}/publications"
        statuses = {"no token": call(publish, "POST", cafile=str(ca))[0], "viewer": call(publish, "POST", token=viewer, cafile=str(ca))[0],
                    "wrong audience": call(publish, "POST", token=other, cafile=str(ca))[0],
                    "tampered": call(publish, "POST", token=(data or "x")[:-2] + "ab", cafile=str(ca))[0]}
        record("publisher refuses: no token 401, viewer 403, wrong audience 401, tampered 401", statuses == {"no token": 401, "viewer": 403, "wrong audience": 401, "tampered": 401}, str(statuses))
        strict = call(publish, "POST", token=data)  # default trust store: the private CA must be refused
        record("strict TLS: refused without the session CA", strict[0] == 0, str(strict[1])[:70])
        first = call(publish, "POST", token=data, cafile=str(ca))
        body1 = first[1] or {}
        record("first transfer from an empty catalogue", first[0] == 200 and body1.get("uploaded", 0) > 0 and body1.get("reused_publication") is False,
               f"{first[0]} references {body1.get('references')}, unique objects {body1.get('unique_objects')}, uploaded {body1.get('uploaded')}")
        second = call(publish, "POST", token=data, cafile=str(ca))
        body2 = second[1] or {}
        record("idempotent second call (same operation, nothing uploaded)", second[0] == 200 and body2.get("operation_id") == body1.get("operation_id") and body2.get("uploaded") == 0 and body2.get("reused_publication") is True,
               f"{second[0]} uploaded {body2.get('uploaded')}")
        listing = call(catalogue, token=data)[1] or []
        versions = call(f"{catalogue}/{DATASET}/versions", token=data)[1] or []
        gold = [v for v in versions if v.get("version") == GOLD]
        silver = [v for v in versions if v.get("version", "").startswith(SILVER_PREFIX)]
        record("catalogue: dataset listed, Gold with parent Silver", [d.get("id") for d in listing] == [DATASET] and bool(gold) and bool(silver) and gold[0].get("parent_version") == silver[0].get("version"),
               f"datasets {[d.get('id') for d in listing]}, versions {len(versions)}")
        pubs = call(f"{catalogue}/{DATASET}/versions/{GOLD}/publications", token=data)[1] or []
        record("publications ready (bronze/silver/gold or gold)", bool(pubs), str(sorted(p.get("layer") for p in pubs)))
        record("RBAC on the catalogue: viewer 403, no token 401", (call(catalogue, token=viewer)[0], call(catalogue)[0]) == (403, 401), str((call(catalogue, token=viewer)[0], call(catalogue)[0])))
        # persistence: PostgreSQL and the object store restart; catalogue identical, publication still idempotent
        kubectl(args.context, "delete", "pod", "ms03-db-0", "ms03-minio-0", "--wait=true")
        for app in ("ms03-db", "ms03-minio"):
            kubectl(args.context, "wait", "--for=condition=ready", "pod", "-l", f"app={app}", "--timeout=180s")
        time.sleep(10)
        data = login("data")
        listing2 = call(catalogue, token=data)[1] or []
        third = call(publish, "POST", token=data, cafile=str(ca))[1] or {}
        record("persistence after database and object-store restart", [d.get("id") for d in listing2] == [DATASET] and third.get("uploaded") == 0 and third.get("operation_id") == body1.get("operation_id"),
               f"datasets {[d.get('id') for d in listing2]}, uploaded {third.get('uploaded')}")
    finally:
        for forward in forwards:
            forward.terminate()
        ca.unlink(missing_ok=True)
    Path(args.output).write_text(json.dumps({"checks": results}, indent=1), encoding="utf-8")
    failed = [r["check"] for r in results if not r["ok"]]
    print(f"{len(results) - len(failed)}/{len(results)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
