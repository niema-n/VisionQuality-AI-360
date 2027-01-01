# ruff: noqa: E501
"""Positive promotion, version change and rollback on an isolated qualification product, through the gateway.

Runs inside the net4 gateway namespace (net4.py run). The product is a synthetic qualification fixture registered by an
earlier QA run (two real PatchCore artifacts); it is deployable only because the net4 registry runs with
MS04_QUALIFICATION=true. No model is trained or promoted: only the selection of an already approved version changes.
Frozen products (bottle, metal_nut, screw) are only read. Writes /out/rollback-results.json.
"""

import io
import json
import sys

sys.path.insert(0, "/g")
from gw import call, login  # noqa: E402
from PIL import Image  # noqa: E402

PRODUCT = sys.argv[1] if len(sys.argv) > 1 else "qa_l15_c3a4d9"
RESULT = {"product": PRODUCT, "steps": []}


def step(name, **data):
    RESULT["steps"].append({"step": name, **data})
    print(name, json.dumps(data)[:300], flush=True)


def image_bytes():
    image = Image.open("/ds/bottle/test/good/005.png").convert("RGB")
    image.putpixel((0, 0), (9, 8, 7))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


PNG = image_bytes()
admin_registry = login("admin", "ms04")
admin_vision = login("admin", "ms02")


def infer(label):
    status, body, _ = call(
        "POST",
        f"/ms02/v1/products/{PRODUCT}/analyses?visuals=false",
        raw=PNG,
        token=admin_vision,
        headers={"Content-Type": "image/png"},
    )
    assert status == 200, f"{label}: inference {status} {str(body)[:160]}"
    row = {
        k: body.get(k)
        for k in (
            "l07_run_id",
            "model_version",
            "registry_name",
            "registry_version",
            "raw_score",
            "above_threshold",
            "image_threshold",
            "decision",
        )
    }
    step(f"inference:{label}", **row)
    return row


status, models, _ = call("GET", "/ms04/v1/models", token=admin_registry)
versions = sorted((m for m in models if m["product"] == PRODUCT), key=lambda m: m["version"])
assert len(versions) >= 2, versions
by_id = {m["id"]: m for m in versions}
step(
    "registry_versions",
    versions=[(m["id"][:8], m["version"], m["status"], m["sha256"][:12], m["fixture"]) for m in versions],
)
status, history, _ = call("GET", f"/ms04/v1/deployments/experimental/{PRODUCT}", token=admin_registry)
generation, current = history[0]["generation"], history[0]["model_id"]
other = next(m["id"] for m in versions if m["id"] != current and m["status"] in {"APPROVED", "DEPLOYED"})
assert by_id[current]["sha256"] != by_id[other]["sha256"], "the two versions must have different artifacts"
step("initial_state", generation=generation, current=current[:8], alternative=other[:8])

status, events, _ = call("GET", f"/ms04/v1/models/{other}/events", token=admin_registry)
step(
    "approval_history_of_alternative",
    status=status,
    events=[
        (e.get("kind") or e.get("event"), e.get("to_status") or e.get("status"), (e.get("at") or "")[:19])
        for e in (events if isinstance(events, list) else [])
    ][:6],
)

before = infer("initial")
assert before["l07_run_id"] == current and before["model_version"] == by_id[current]["sha256"]

# RBAC refusals first (no state change)
refusals = {}
for user in ("viewer", "operator", "ml", "quality", "data"):
    try:
        token = login(user, "ms04")
    except AssertionError:
        refusals[user] = "no ms04 token"
        continue
    status, _, _ = call(
        "POST",
        f"/ms04/v1/deployments/experimental/{PRODUCT}",
        {"model_id": other, "expected_generation": generation, "reason": "must be refused"},
        token=token,
    )
    refusals[user] = status
    assert status in (401, 403), (user, status)
step("rbac_refusals_for_selection", **refusals)

status, answer, _ = call(
    "POST",
    f"/ms04/v1/deployments/experimental/{PRODUCT}",
    {"model_id": other, "expected_generation": generation + 5, "reason": "stale generation"},
    token=admin_registry,
)
step("stale_generation_refused", status=status)
assert status == 409, status

status, answer, _ = call(
    "POST",
    f"/ms04/v1/deployments/experimental/{PRODUCT}",
    {"model_id": other, "expected_generation": generation, "reason": "net5 qualification: select alternative version"},
    token=admin_registry,
)
step("select_alternative", status=status, body=str(answer)[:200])
assert status in (200, 201), status
changed = infer("after_selection")
assert changed["l07_run_id"] == other and changed["model_version"] == by_id[other]["sha256"], (
    "MS02 must serve the selected version"
)
assert changed["model_version"] != before["model_version"]

status, answer, _ = call(
    "POST",
    f"/ms04/v1/deployments/experimental/{PRODUCT}/rollbacks",
    {"model_id": current, "expected_generation": generation + 1, "reason": "net5 qualification: rollback"},
    token=admin_registry,
)
step("rollback", status=status, body=str(answer)[:200])
assert status in (200, 201), status
restored = infer("after_rollback")
assert restored["l07_run_id"] == current and restored["model_version"] == before["model_version"]
assert restored["raw_score"] == before["raw_score"] and restored["registry_version"] == before["registry_version"], (
    "restored inference must be identical"
)
step(
    "restored_identical",
    same_sha=True,
    same_score=restored["raw_score"] == before["raw_score"],
    score_changed_between_versions=changed["raw_score"] != before["raw_score"],
)

status, history, _ = call("GET", f"/ms04/v1/deployments/experimental/{PRODUCT}", token=admin_registry)
step("history", entries=[(h["generation"], h["kind"], h["model_id"][:8]) for h in history[:4]])
status, frozen, _ = call("GET", "/ms04/v1/models", token=admin_registry)
RESULT["frozen_untouched"] = {
    m["product"]: m["status"]
    for m in frozen
    if m["product"] in {"bottle", "metal_nut", "screw"} and m["algorithm"] == "patchcore"
}
RESULT["verdict"] = "PASS"
json.dump(RESULT, open("/out/rollback-results.json", "w"), indent=1)
print("PASS positive promotion, selection, rollback and MS02 restoration", flush=True)
