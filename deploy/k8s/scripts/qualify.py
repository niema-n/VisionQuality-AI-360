# ruff: noqa: E501
"""Qualify the light profile in the kind cluster (L16.3). Prints and writes results, never a credential.

Checks: workloads ready, JWT login / JWKS / RBAC through the Kubernetes Service DNS name, NetworkPolicy enforcement (a
forbidden connection must fail), PostgreSQL persistence across a pod restart, API pod restart (token still valid, stable
signing key), rolling update without failed probes and rollback. Passwords are generated in memory for the run only.

  python deploy/k8s/scripts/qualify.py [--context kind-vq360] [--output docs/refactoring/l16-3/qualification.json]
"""

from __future__ import annotations

import argparse
import base64
import json
import secrets
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
NS = "vq360"
IMAGE = "vq360-ms07:net11"
POD = """apiVersion: v1
kind: Pod
metadata: {{name: {name}, namespace: vq360, labels: {{role: {role}}}}}
spec:
  automountServiceAccountToken: false
  restartPolicy: Never
  securityContext: {{runAsNonRoot: true, runAsUser: 10001, runAsGroup: 10001, seccompProfile: {{type: RuntimeDefault}}}}
  containers:
    - name: c
      image: {image}
      imagePullPolicy: IfNotPresent
      command: ["sleep", "3600"]
      securityContext: {{allowPrivilegeEscalation: false, readOnlyRootFilesystem: true, capabilities: {{drop: [ALL]}}}}
      resources: {{requests: {{cpu: 10m, memory: 32Mi}}, limits: {{cpu: 200m, memory: 128Mi}}}}
"""
HTTP = """
import json, sys, urllib.request as u, urllib.error as e
a = json.load(sys.stdin)
req = u.Request(a["url"], method=a.get("method", "GET"), headers=a.get("headers", {}),
                data=json.dumps(a["body"]).encode() if a.get("body") else None)
try:
    with u.urlopen(req, timeout=a.get("timeout", 5)) as r:
        raw = r.read()
        print(json.dumps({"status": r.status, "body": json.loads(raw) if raw[:1] in b"{[" else None}))
except e.HTTPError as err:
    print(json.dumps({"status": err.code}))
except Exception as err:
    print(json.dumps({"status": 0, "error": type(err).__name__}))
"""


class Run:
    def __init__(self, context: str) -> None:
        self.context = context
        self.results: list[dict] = []

    def kubectl(self, *args: str, stdin: str | None = None, timeout: int = 180) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["kubectl", "--context", self.context, "-n", NS, *args], input=stdin, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=timeout,
        )

    def record(self, name: str, ok: bool, detail: str = "") -> bool:
        self.results.append({"check": name, "ok": ok, "detail": detail})
        print(("PASS " if ok else "FAIL ") + name + (f" - {detail}" if detail else ""), flush=True)
        return ok

    def http(self, pod: str, url: str, **kwargs) -> dict:
        done = self.kubectl("exec", "-i", pod, "--", "python", "-c", HTTP, stdin=json.dumps({"url": url, **kwargs}))
        try:
            return json.loads(done.stdout.strip().splitlines()[-1])
        except (IndexError, ValueError):
            return {"status": -1, "error": done.stderr[-120:]}

    def wait(self, kind: str, selector: str, condition: str = "ready", seconds: int = 240) -> bool:
        return self.kubectl("wait", f"--for=condition={condition}", kind, "-l", selector, f"--timeout={seconds}s").returncode == 0


def login(run: Run, pod: str, username: str, password: str) -> str | None:
    answer = run.http(pod, "http://ms07-auth:8000/v1/auth/login", method="POST", body={"username": username, "password": password},
                      headers={"Content-Type": "application/json"})
    return (answer.get("body") or {}).get("access_token") if answer["status"] == 200 else None


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--context", default="kind-vq360")
    parser.add_argument("--output", default=str(REPO / "docs/refactoring/l16-3/qualification.json"))
    parser.add_argument("--reset", action="store_true",
                        help="recreate the MS07 database (StatefulSet, PVC, migration Job) first: accounts get fresh random passwords")
    args = parser.parse_args(argv)
    run = Run(args.context)
    started = time.time()
    if args.reset:  # the cluster is disposable: only the MS07 database of this namespace is recreated
        run.kubectl("delete", "statefulset/ms07-db", "job/ms07-migrate", "--ignore-not-found", "--wait=true")
        run.kubectl("delete", "pvc/data-ms07-db-0", "--ignore-not-found", "--wait=true")
        overlay = REPO / "deploy/k8s/overlays/light"
        subprocess.run(["kubectl", "--context", args.context, "apply", "-k", str(overlay)], capture_output=True, check=False)
        run.kubectl("rollout", "restart", "deploy/ms07-api")
    run.record("workloads ready", all(run.wait(k, s) for k, s in (("pod", "app=ms07-db"), ("pod", "app=ms07-api"), ("pod", "app=portal")))
               and run.kubectl("wait", "--for=condition=complete", "job/ms07-migrate", "--timeout=120s").returncode == 0)
    for name, role in (("qclient", "qualification-client"), ("intruder", "intruder")):
        run.kubectl("delete", "pod", name, "--ignore-not-found", "--wait=true")
        run.kubectl("apply", "-f", "-", stdin=POD.format(name=name, role=role, image=IMAGE))
    run.record("probe pods ready", run.wait("pod", "role=qualification-client", seconds=120) and run.wait("pod", "role=intruder", seconds=120))
    passwords = {"admin": secrets.token_urlsafe(24), "operator": secrets.token_urlsafe(24)}
    plan = {"admin": {"username": "vq-admin", "password": passwords["admin"]},
            "users": [{"username": "vq-operator", "role": "operator", "password": passwords["operator"]}]}
    script = base64.b64encode((REPO / "services/visionquality-frontend/deploy/provision_identity.py").read_bytes()).decode("ascii")
    pod = run.kubectl("get", "pod", "-l", "app=ms07-api", "-o", "jsonpath={.items[0].metadata.name}").stdout.strip()
    provisioned = run.kubectl("exec", "-i", pod, "--", "python", "-c", "import base64,sys; exec(base64.b64decode(sys.argv[1]))", script,
                              stdin=json.dumps(plan))
    run.record("accounts provisioned (admin, operator)", provisioned.returncode == 0, "values not printed")
    token_admin = login(run, "qclient", "vq-admin", passwords["admin"])
    token_operator = login(run, "qclient", "vq-operator", passwords["operator"])
    run.record("JWT login through the Service DNS name ms07-auth", bool(token_admin and token_operator))
    jwks = run.http("qclient", "http://ms07-auth:8000/.well-known/jwks.json")
    run.record("JWKS served (RS256 key)", jwks["status"] == 200 and bool((jwks.get("body") or {}).get("keys")))
    bearer = lambda t: {"Authorization": f"Bearer {t}"}  # noqa: E731
    users_url = "http://ms07-auth:8000/v1/users?limit=5"
    statuses = (run.http("qclient", users_url)["status"], run.http("qclient", users_url, headers=bearer(token_operator))["status"],
                run.http("qclient", users_url, headers=bearer(token_admin))["status"])
    run.record("RBAC: no token 401, operator 403, administrator 200", statuses == (401, 403, 200), str(statuses))
    # NetworkPolicy: the intruder (no allowed label) must not reach the API or the database; the client must not reach the database
    blocked_api = run.http("intruder", "http://ms07-auth:8000/health/live", timeout=4)["status"] == 0
    reach_api = run.http("qclient", "http://ms07-auth:8000/health/live")["status"] == 200
    blocked_portal = run.http("intruder", "http://visionquality-frontend:8080/", timeout=4)["status"] == 0
    db_probe = subprocess.run(["kubectl", "--context", args.context, "-n", NS, "exec", "qclient", "--", "python", "-c",
                               "import socket;s=socket.socket();s.settimeout(4);s.connect(('ms07-db',5432))"], capture_output=True, text=True)
    run.record("NetworkPolicy enforced: intruder blocked, labelled client allowed", blocked_api and blocked_portal and reach_api,
               f"intruder->api blocked={blocked_api}, intruder->portal blocked={blocked_portal}, client->api allowed={reach_api}")
    run.record("NetworkPolicy enforced: client cannot reach PostgreSQL directly", db_probe.returncode != 0)
    # persistence: the database pod is deleted; the StatefulSet recreates it on the same PVC and the account still logs in
    run.kubectl("delete", "pod", "ms07-db-0", "--wait=true")
    ready = run.wait("pod", "app=ms07-db", seconds=240)
    time.sleep(10)
    again = None
    for _ in range(12):
        again = login(run, "qclient", "vq-admin", passwords["admin"])
        if again:
            break
        time.sleep(5)
    run.record("persistence: administrator still logs in after PostgreSQL pod restart (same PVC)", ready and bool(again))
    # API pod restart: a token issued before still validates (stable signing key from the Secret)
    before = login(run, "qclient", "vq-admin", passwords["admin"])
    run.kubectl("delete", "pod", "-l", "app=ms07-api", "--wait=true")
    run.wait("pod", "app=ms07-api", seconds=240)
    time.sleep(3)
    after = run.http("qclient", users_url, headers=bearer(before))["status"] if before else -1
    run.record("API pod restart: token issued before the restart is still accepted", after == 200, f"status {after}")
    # rolling update: a new pod-template revision must replace the pod without a failed readiness (probe from the client)
    revision = run.kubectl("get", "deploy", "ms07-api", "-o", "jsonpath={.metadata.annotations.deployment\\.kubernetes\\.io/revision}").stdout
    run.kubectl("patch", "deploy", "ms07-api", "-p", json.dumps({"spec": {"template": {"metadata": {"labels": {"rollout": str(int(time.time()))}}}}}))
    failures, checks = 0, 0
    deadline = time.time() + 240
    while time.time() < deadline:
        status = run.kubectl("rollout", "status", "deploy/ms07-api", "--timeout=2s")
        checks += 1
        if run.http("qclient", "http://ms07-auth:8000/health/ready", timeout=3)["status"] != 200:
            failures += 1
        if status.returncode == 0:
            break
    new_revision = run.kubectl("get", "deploy", "ms07-api", "-o", "jsonpath={.metadata.annotations.deployment\\.kubernetes\\.io/revision}").stdout
    run.record("rolling update: no failed readiness check while replacing the pod", failures == 0 and new_revision != revision,
               f"{checks} checks, {failures} failed, revision {revision} -> {new_revision}")
    undo = run.kubectl("rollout", "undo", "deploy/ms07-api")
    waited = run.kubectl("rollout", "status", "deploy/ms07-api", "--timeout=180s")
    labels = run.kubectl("get", "deploy", "ms07-api", "-o", "jsonpath={.spec.template.metadata.labels}").stdout
    run.record("rollback: previous revision restored and ready", undo.returncode == 0 and waited.returncode == 0 and "rollout" not in labels, labels)
    run.kubectl("delete", "pod", "qclient", "intruder", "--ignore-not-found", "--wait=false")
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    summary = {"context": args.context, "seconds": round(time.time() - started), "passed": sum(r["ok"] for r in run.results),
               "total": len(run.results), "results": run.results}
    out.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{summary['passed']}/{summary['total']} checks passed in {summary['seconds']} s -> {out}")
    return 0 if summary["passed"] == summary["total"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
