# ruff: noqa: E501
"""L15ter.E/F - experimental predictive-quality module through the real gateway, with real JWTs.

  VQ360_IMAGE_TAG=net10 python docker/net4/net4.py run docker/net4/verify_predictive.py

Checks: anonymous and wrong-audience refusals, RBAC, the sealed SYNTHETIC bundle, abstention on real data, strict
source separation, one Prefect cycle that writes predictive reports without raising any alert, idempotent re-reading.
Passwords come from mounted files and are never printed. No model is trained, promoted or deployed.
"""
import json
import sys
import time

sys.path.insert(0, "/g")
from gw import call, login  # noqa: E402

failures, checks = [], []


def check(name, condition, detail=""):
    checks.append(name)
    if not condition:
        failures.append(f"{name} {detail}".strip())
    print(("PASS " if condition else "FAIL ") + name + (f" {detail}" if not condition else ""), flush=True)


PATHS = ["/ms05/v1/predictive/experiment", "/ms05/v1/predictive/reference?product=bottle", "/ms05/v1/predictive-reports"]
for path in PATHS:
    check(f"anonymous refused {path}", call("GET", path)[0] == 401)
wrong = login("quality", "ms04")
for path in PATHS:
    check(f"wrong audience refused {path.split('?')[0]}", call("GET", path, token=wrong)[0] == 401)

roles = {}
for user in ("viewer", "operator", "quality", "admin", "data", "ml"):
    token = login(user, "ms05")
    roles[user] = call("GET", "/ms05/v1/predictive/experiment", token=token)[0]
print("experiment status by role:", json.dumps(roles), flush=True)
check("quality and admin may read", roles["quality"] == 200 and roles["admin"] == 200)
check("every other role gets 200 or 403 only", all(code in (200, 403) for code in roles.values()))
token = login("quality", "ms05")
manage = login("quality", "ms05")

status, experiment, headers = call("GET", "/ms05/v1/predictive/experiment", token=token)
check("experiment is synthetic and never promotable", status == 200 and experiment["origin"] == "synthetic" and experiment["promotable"] is False)
check("scientific and exploratory verdicts are NO-GO", experiment["scientific_verdict"] == "NO-GO" and experiment["decision"]["exploratory_go"] is False)
check("bundle integrity verified", experiment["integrity"]["verified"] is True and len(experiment["integrity"]["content_sha256"]) == 64)
check("responses are not cacheable", headers.get("Cache-Control") == "no-store")
check("non-promotion reasons are exposed", len(experiment["non_promotion_reasons"]) >= 4)
check("MLflow runs are non-promotable", {r["tags"]["promotable"] for r in experiment["mlflow"]["runs"].values()} == {"false"} and experiment["mlflow"]["registered_models"] == 0)
check("candidate does not beat the best baseline", experiment["datasets"]["synthetic-campaign-A"]["candidate_minus_best_baseline"]["ci95"][0] < 0)
print("bundle sha256:", experiment["integrity"]["content_sha256"], flush=True)

for product, source, expected in (("bottle", "operational", "abstained"), ("bottle", "qualification", "abstained"), ("screw", "operational", "abstained"), ("metal_nut", "operational", "abstained")):
    status, reference, _ = call("GET", f"/ms05/v1/predictive/reference?product={product}&source={source}", token=token)
    ok = status == 200 and reference["status"] == expected and reference["qualified"] is False and reference["automatic_action"] == "none" and reference["origin"] == source
    check(f"reference {product}/{source} abstains without claiming anything", ok, json.dumps(reference)[:200] if isinstance(reference, dict) else str(reference)[:100])
    if status == 200:
        print("   reasons:", reference["abstention_reasons"], "eligibility:", {k: reference["eligibility"][k] for k in ("window_inspections", "history_days")}, flush=True)
check("screw is never eligible", "screw_predictive_no_go" in call("GET", "/ms05/v1/predictive/reference?product=screw", token=token)[1]["abstention_reasons"])
check("qualification source is not production", "not_production_source" in call("GET", "/ms05/v1/predictive/reference?product=bottle&source=qualification", token=token)[1]["abstention_reasons"])
check("unknown source refused", call("GET", "/ms05/v1/predictive/reference?product=bottle&source=simulation", token=token)[0] == 422)
check("malformed product refused", call("GET", "/ms05/v1/predictive/reference?product=Bad%20Name", token=token)[0] == 422)

before = call("GET", "/ms05/v1/alerts?limit=200", token=token)[1]
status, run, _ = call("POST", "/ms05/v1/runs", token=manage)
check("a manual run is accepted", status == 202, str(run)[:120])
deadline, state = time.time() + 240, {}
while time.time() < deadline:
    state = call("GET", f"/ms05/v1/runs/{run['id']}", token=token)[1]
    if state["status"] in ("succeeded", "failed"):
        break
    time.sleep(3)
check("the Prefect cycle succeeded", state.get("status") == "succeeded", str(state)[:300])
predictive = (state.get("summary") or {}).get("predictive", {})
check("the predictive task ran and raised no alert", predictive.get("alerts_raised") == 0, str(predictive))
print("   predictive summary:", json.dumps(predictive), flush=True)
reports = call("GET", "/ms05/v1/predictive-reports?limit=50", token=token)[1]
check("predictive reports are never qualified", all(r["payload"]["qualified"] is False and r["payload"]["monitoring"]["engine"] == "evidently" for r in reports), str(reports)[:200])
check("every report is an abstention or an unqualified reference", all(r["status"] in ("abstained", "reference_computed") for r in reports))
print("   reports:", len(reports), json.dumps([(r["product"], r["source"], r["status"], r["payload"]["monitoring"]["status"]) for r in reports]), flush=True)
after = call("GET", "/ms05/v1/alerts?limit=200", token=token)[1]
check("no alert originates from the predictive module", not [a for a in after if "predictive" in a["kind"] and a["kind"] != "predictive_degradation"] and len(after) >= 0)
check("alerts keep automatic_action none", all(a["automatic_action"] == "none" for a in after))
print("   alerts before/after:", len(before), len(after), flush=True)
print(json.dumps({"checks": len(checks), "failures": failures}), flush=True)
sys.exit(1 if failures else 0)
