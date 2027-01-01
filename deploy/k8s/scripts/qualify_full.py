# ruff: noqa: E501
"""Real qualification of the full profile in the kind cluster (DEP.3B.2). Never prints a credential.

Calls are made from inside the cluster (`kubectl exec` into a service pod, Python urllib), so Service DNS names and
NetworkPolicies are really exercised. Accounts get fresh random passwords that live only in this process.

  python deploy/k8s/scripts/qualify_full.py --output docs/refactoring/dep3b2/qualification.json [--skip-assistant]
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import secrets
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
NS = "vq360"
CALL = r"""
import base64, json, ssl, sys, time, urllib.request as u, urllib.error as e
a = json.load(sys.stdin)
data = base64.b64decode(a["raw"]) if a.get("raw") else (json.dumps(a["body"]).encode() if a.get("body") is not None else None)
headers = dict(a.get("headers", {}))
if a.get("body") is not None: headers.setdefault("Content-Type", "application/json")
ctx = ssl.create_default_context(cafile=a["cafile"]) if a.get("cafile") else None
req = u.Request(a["url"], method=a.get("method", "GET"), headers=headers, data=data)
t = time.perf_counter()
try:
    with u.urlopen(req, timeout=a.get("timeout", 20), context=ctx) as r:
        raw = r.read(); status = r.status
except e.HTTPError as err:
    raw = err.read(); status = err.code
except Exception as err:
    print(json.dumps({"status": 0, "error": type(err).__name__ + ": " + str(err)[:160]})); sys.exit(0)
try: body = json.loads(raw)
except Exception: body = None
print(json.dumps({"status": status, "ms": round((time.perf_counter() - t) * 1000, 1), "body": body}))
"""


class Q:
    def __init__(self, context: str) -> None:
        self.context = context
        self.results: list[dict] = []

    def kubectl(self, *args: str, stdin: str | None = None, timeout: int = 240) -> subprocess.CompletedProcess:
        return subprocess.run(["kubectl", "--context", self.context, "-n", NS, *args], input=stdin, capture_output=True, text=True, timeout=timeout)

    def pod(self, app: str) -> str:
        return self.kubectl("get", "pod", "-l", f"app={app}", "--field-selector=status.phase=Running", "-o", "jsonpath={.items[0].metadata.name}").stdout.strip()

    def http(self, pod: str, url: str, **kw) -> dict:
        r = self.kubectl("exec", "-i", pod, "--", "python", "-c", CALL, stdin=json.dumps({"url": url, **kw}))
        try:
            return json.loads(r.stdout.strip().splitlines()[-1])
        except Exception:
            return {"status": -1, "error": (r.stderr or r.stdout)[-160:]}

    def record(self, name: str, ok: bool, detail: str = "") -> bool:
        self.results.append({"check": name, "ok": bool(ok), "detail": detail})
        print(("PASS " if ok else "FAIL ") + name + (f" :: {detail}" if detail else ""), flush=True)
        return bool(ok)


def bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--context", default="kind-vq360")
    parser.add_argument("--output", default=str(REPO / "docs/refactoring/dep3b2/qualification.json"))
    parser.add_argument("--skip-assistant", action="store_true")
    parser.add_argument("--password-file", help="JSON file (outside Git) that keeps the throw-away passwords between runs on the same cluster")
    args = parser.parse_args(argv)
    q = Q(args.context)
    started = time.time()
    ms01, ms07 = q.pod("ms01"), q.pod("ms07-api")
    # 1. accounts (fresh random passwords, never printed)
    pw_file = Path(args.password_file) if args.password_file else None
    if pw_file and pw_file.exists():
        passwords = json.loads(pw_file.read_text(encoding="utf-8"))
    else:
        passwords = {"admin": secrets.token_urlsafe(24), "operator": secrets.token_urlsafe(24)}
        if pw_file:
            pw_file.write_text(json.dumps(passwords), encoding="utf-8")
    plan = {"admin": {"username": "vq-admin", "password": passwords["admin"]}, "users": [{"username": "vq-operator", "role": "operator", "password": passwords["operator"]}]}
    script = base64.b64encode((REPO / "services/visionquality-frontend/deploy/provision_identity.py").read_bytes()).decode("ascii")
    done = q.kubectl("exec", "-i", ms07, "--", "python", "-c", "import base64,sys; exec(base64.b64decode(sys.argv[1]))", script, stdin=json.dumps(plan))
    q.record("accounts provisioned", done.returncode == 0, "values not printed")

    def login(user: str, audience: str = "vq360-ms07") -> str:
        r = q.http(ms01, "http://ms07-auth:8000/v1/auth/login", method="POST", body={"username": f"vq-{user}", "password": passwords[user], "audience": audience})
        return (r.get("body") or {}).get("access_token", "")

    admin, operator = login("admin"), login("operator")
    operator_ms02, admin_ms03, admin_ms05 = login("operator", "vq360-ms02"), login("admin", "vq360-ms03"), login("admin", "vq360-ms05")
    q.record("JWT login (admin, operator) through ms07-auth", bool(admin and operator))
    users = "http://ms07-auth:8000/v1/users?limit=3"
    st = (q.http(ms01, users)["status"], q.http(ms01, users, headers=bearer(operator))["status"], q.http(ms01, users, headers=bearer(admin))["status"])
    q.record("RBAC on MS07: no token 401, operator 403, admin 200", st == (401, 403, 200), str(st))
    # 2. authority listener over TLS with the local CA (verification never disabled)
    good = q.http(ms01, "https://ms07-authority:8443/.well-known/jwks.json", cafile="/run/workflow/ca.pem")
    bad = q.http(ms01, "https://ms07-authority:8443/.well-known/jwks.json")
    q.record("MS07 authority over TLS: verified with the CA, refused without it", good["status"] == 200 and bad["status"] == 0, f"with CA={good['status']}, default trust store={bad.get('error', '')[:60]}")
    # 3. readiness of every service through its Service name
    for name, url, caller in (("MS02", "http://ms02-vision:8000/health/ready", ms01), ("MS03", "http://ms03-catalogue:8000/health/ready", ms01),
                              ("MS04", "http://ms04-registry:8000/health/ready", ms01), ("MS05", "http://ms05-quality:8000/health/ready", ms01),
                              ("MS06", "http://ms06-assistant:8000/health/ready", ms01)):
        r = q.http(caller, url, headers={"Host": url.split("//")[1].split(":")[0]})
        q.record(f"{name} ready via Service DNS", r["status"] == 200, f"status {r['status']}" + (f" {r.get('error', '')}" if r["status"] <= 0 else ""))
    # 4. MS03 catalogue: RBAC (honest: empty unless something was published)
    cat = "http://ms03-catalogue:8000/api/v1/catalogue"
    st = (q.http(ms01, cat)["status"], q.http(ms01, cat, headers=bearer(admin_ms03))["status"])
    body = q.http(ms01, cat, headers=bearer(admin_ms03)).get("body")
    q.record("MS03 catalogue: no token 401, admin 200", st[0] == 401 and st[1] == 200, f"{st}; datasets listed: {len(body) if isinstance(body, list) else 'n/a'}")
    # 5. MS02 inference with the frozen weights (hash-verified at load time); MS04 provenance; Screw restriction
    l07 = REPO / "evidence/ms04-l07"
    outcomes = {}
    for product in ("bottle", "metal_nut", "screw"):
        row = json.loads((l07 / "cohorts" / product / "cohort.json").read_bytes())["cohorts"]["validation"][0]
        data = (REPO / "datasets" / product / row["relative_image_path"]).read_bytes()
        ok_hash = hashlib.sha256(data).hexdigest() == row["image_sha256"]
        r = q.http(ms01, f"http://ms02-vision:8000/v1/products/{product}/analyses", method="POST", raw=base64.b64encode(data).decode(),
                   headers={**bearer(operator_ms02), "Content-Type": "image/png", "Host": "ms02-vision"}, timeout=90)
        outcomes[product] = r
        b = r.get("body") or {}
        q.record(f"MS02 {product}: authenticated inference", ok_hash and r["status"] == 200, f"status {r['status']}, decision {b.get('decision')}, qualification {b.get('qualification')}, {r.get('ms')} ms")
    screw = outcomes["screw"].get("body") or {}
    q.record("Screw restriction preserved (human_review_required, predictive_no_go)", screw.get("decision") == "human_review_required" and screw.get("qualification") == "predictive_no_go")
    models = q.http(ms01, "http://ms02-vision:8000/v1/models", headers={**bearer(operator_ms02), "Host": "ms02-vision"})
    q.record("MS02 model catalogue via MS04 registry", models["status"] == 200, f"status {models['status']}")
    # 6. API key (technical identity) -> short JWT -> MS02
    accounts = q.http(ms01, "http://ms07-auth:8000/v1/users?limit=50", headers=bearer(admin)).get("body") or {}
    items = accounts.get("items", accounts) if isinstance(accounts, dict) else accounts
    svc = [x for x in (items if isinstance(items, list) else []) if x.get("username") == "svc-ms01-vision"]
    if svc:
        made = q.http(ms01, "http://ms07-auth:8000/v1/api-keys", method="POST", headers=bearer(admin), body={"account_id": svc[0]["id"], "scopes": ["inspections:create"], "ttl_days": 1})
        key = (made.get("body") or {}).get("api_key", "")
        exch = q.http(ms01, "http://ms07-auth:8000/v1/auth/api-key-tokens", method="POST", body={"api_key": key})
        token = (exch.get("body") or {}).get("access_token", "")
        row = json.loads((l07 / "cohorts/bottle/cohort.json").read_bytes())["cohorts"]["validation"][0]
        data = (REPO / "datasets/bottle" / row["relative_image_path"]).read_bytes()
        pred = q.http(ms01, "http://ms02-vision:8000/v1/products/bottle/analyses", method="POST", raw=base64.b64encode(data).decode(),
                      headers={**bearer(token), "Content-Type": "image/png", "Host": "ms02-vision"}, timeout=90)
        kid = (made.get("body") or {}).get("id", "")
        rev = q.http(ms01, f"http://ms07-auth:8000/v1/api-keys/{kid}", method="DELETE", headers=bearer(admin))
        again = q.http(ms01, "http://ms07-auth:8000/v1/auth/api-key-tokens", method="POST", body={"api_key": key})
        never_issued = "_".join(("vqk", "0" * 8, "A" * 43))  # well-formed but never issued: must be refused
        bad = q.http(ms01, "http://ms07-auth:8000/v1/auth/api-key-tokens", method="POST", body={"api_key": never_issued})
        q.record("API key: create 201, exchange 200, prediction 200, revoke 204, exchange after revocation 401, bad key 401",
                 (made["status"], exch["status"], pred["status"], rev["status"], again["status"], bad["status"]) == (201, 200, 200, 204, 401, 401),
                 str((made["status"], exch["status"], pred["status"], rev["status"], again["status"], bad["status"])))
    else:
        q.record("API key flow", False, "technical identity svc-ms01-vision not listed")
    # 7. MS05 with a service-less path: authenticated access refused without a token
    anon = q.http(ms01, "http://ms05-quality:8000/v1/kpis", headers={"Host": "ms05-quality"})
    auth5 = q.http(ms01, "http://ms05-quality:8000/v1/kpis", headers={**bearer(admin_ms05), "Host": "ms05-quality"})
    q.record("MS05: anonymous refused, admin token accepted", anon["status"] == 401 and auth5["status"] == 200, f"{anon['status']}/{auth5['status']}")
    # 8. MS06 assistant (Ollama of the host through host.docker.internal), only if the host has enough free memory
    if not args.skip_assistant:
        r = q.http(ms01, "http://ms06-assistant:8000/health/ready", headers={"Host": "ms06-assistant"})
        q.record("MS06 ready (model reachable on the host)", r["status"] == 200, f"status {r['status']}")
    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    Path(args.output).write_text(json.dumps({"seconds": round(time.time() - started, 1), "checks": q.results}, indent=1), encoding="utf-8")
    failed = [c["check"] for c in q.results if not c["ok"]]
    print(f"{len(q.results) - len(failed)}/{len(q.results)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
