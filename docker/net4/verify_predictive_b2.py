# ruff: noqa: E501
"""L15ter.G T3 - the ELIGIBLE rule-B2 path end to end in the isolated stack, with controlled QA facts.

  python docker/net4/seed_predictive_qualification.py            # QA products qa_l15ter_b2 / qa_l15ter_b2_calm, isolated MS05 only
  VQ360_IMAGE_TAG=net10 python docker/net4/net4.py run docker/net4/verify_predictive_b2.py

Real JWTs through the gateway. Checks that real products never become eligible, that QA facts stay under QA products,
that the Prefect cycle writes unqualified references and Evidently monitoring, and that no alert is raised.
"""
import json
import sys
import time

sys.path.insert(0, "/g")
from gw import call, login  # noqa: E402

failures = []


def check(name, condition, detail=""):
    if not condition:
        failures.append(f"{name} {detail}".strip())
    print(("PASS " if condition else "FAIL ") + name + (f" {detail}" if not condition else ""), flush=True)


# the QA products exist ONLY in this isolated stack: register them in its catalogue so that the portal can select them
for code, name in (("qa_l15ter_b2", "QA L15ter B2 (fixture isolee)"), ("qa_l15ter_b2_calm", "QA L15ter calme (fixture isolee)")):
    status = call("POST", "/ms04/v1/products", {"code": code, "name": name, "origin": "custom"}, token=login("admin", "ms04"))[0]
    check(f"QA product {code} registered in the isolated catalogue", status in (201, 409), str(status))
token = login("quality", "ms05")
get = lambda path: call("GET", "/ms05/v1" + path, token=token)  # noqa: E731
THRESHOLD = get("/predictive/experiment")[1]["reference_rule"]["threshold"]

# real products stay ineligible and untouched
for product in ("bottle", "metal_nut", "screw"):
    ref = get(f"/predictive/reference?product={product}")[1]
    check(f"real product {product} still abstains", ref["status"] == "abstained" and ref["eligibility"]["window_inspections"] < 20, str(ref["abstention_reasons"]))
kpis = get("/kpis?window_hours=2160")[1]
check("QA facts are kept under QA products", {e["product"] for e in kpis if e["product"].startswith("qa_")} <= {"qa_l15ter_b2", "qa_l15ter_b2_calm"} and any(e["product"].startswith("qa_") for e in kpis))
alerts_before = get("/alerts?limit=200")[1]

# eligible path
high = get("/predictive/reference?product=qa_l15ter_b2")[1]
low = get("/predictive/reference?product=qa_l15ter_b2_calm")[1]
print("   qa_l15ter_b2:", json.dumps({k: high[k] for k in ("status", "signal", "flag_rate_24h")}), json.dumps(high["eligibility"]), flush=True)
print("   qa_l15ter_b2_calm:", json.dumps({k: low[k] for k in ("status", "signal", "flag_rate_24h")}), flush=True)
check("eligible product gets a reference", high["status"] == "reference_computed" and low["status"] == "reference_computed")
check("high flag rate is above the synthetic-calibrated threshold", high["signal"] == "above_rule_threshold" and high["flag_rate_24h"] >= THRESHOLD)
check("calm product is below the threshold", low["signal"] == "below_rule_threshold" and low["flag_rate_24h"] < THRESHOLD)
check("eligibility facts are met", high["eligibility"]["window_inspections"] >= 20 and high["eligibility"]["history_days"] >= 14)
for ref in (high, low):
    check(f"{ref['product']} stays unqualified, non promotable, without action", ref["qualified"] is False and ref["promotable"] is False and ref["automatic_action"] == "none" and ref["origin"] == "operational")
lab = get("/predictive/reference?product=qa_l15ter_b2&source=qualification")[1]
check("the same product under the qualification source abstains (no mixing)", lab["status"] == "abstained" and "not_production_source" in lab["abstention_reasons"])

# Prefect cycle: references + Evidently monitoring
status, run, _ = call("POST", "/ms05/v1/runs", token=token)
check("a manual run is accepted", status == 202, str(run)[:100])
deadline, state = time.time() + 300, {}
while time.time() < deadline:
    state = get(f"/runs/{run['id']}")[1]
    if state["status"] in ("succeeded", "failed"):
        break
    time.sleep(4)
check("the cycle succeeded", state.get("status") == "succeeded", str(state)[:250])
summary = (state.get("summary") or {}).get("predictive", {})
print("   predictive summary:", json.dumps(summary), flush=True)
check("no alert raised by the predictive task", summary.get("alerts_raised") == 0)
reports = {}
for r in get("/predictive-reports?limit=100")[1]:
    if r["run_id"] == run["id"]:
        reports[(r["product"], r["source"])] = r
check("one report per scope for this run, none duplicated", len(reports) == summary.get("scopes") and summary.get("scopes", 0) >= 5)
for product, drift in (("qa_l15ter_b2", True), ("qa_l15ter_b2_calm", False)):
    report = reports[(product, "operational")]
    monitoring = report["payload"]["monitoring"]
    print(f"   {product} monitoring:", json.dumps({k: monitoring.get(k) for k in ("status", "hours", "drifted_columns", "dataset_drift")}), flush=True)
    check(f"{product}: reference computed and monitoring ran with Evidently", report["status"] == "reference_computed" and monitoring["status"] == "ok" and monitoring["engine"] == "evidently")
    check(f"{product}: distribution shift {'detected' if drift else 'absent'}", monitoring["dataset_drift"] is drift)
check("real products abstain in the same cycle", all(reports[(p, "operational")]["status"] == "abstained" for p in ("bottle", "metal_nut", "screw") if (p, "operational") in reports))

# idempotence of the report listing and alerts
alerts_after = get("/alerts?limit=200")[1]
check("no alert mentions a QA product", not [a for a in alerts_after if "qa_l15ter" in json.dumps(a)])
check("alert set unchanged by the predictive module", {a["id"] for a in alerts_after if a["kind"] != "source_unavailable"} >= {a["id"] for a in alerts_before if a["kind"] != "source_unavailable"})
check("alerts keep automatic_action none", all(a["automatic_action"] == "none" for a in alerts_after))
print(json.dumps({"failures": failures}), flush=True)
sys.exit(1 if failures else 0)
