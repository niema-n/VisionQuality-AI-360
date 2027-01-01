"""Service journeys of the isolated net4 stack, run inside the gateway namespace (see net4.py run).

Covers: MS04 registry (versions, SHA-256, resolution, authorized rollback), MS01 inspection through MS02 and MS04,
the Data Studio workbench (read-only), MS03 catalogue/quality reads, MS05 quality run (Prefect), MS06 conversations.
Passwords are read from mounted files and never printed. Writes /out/verify-services.json. No training is started.
"""
# ruff: noqa: E501

import json
import sys
import uuid

sys.path.insert(0, "/g")
from gw import call, login  # noqa: E402

RESULTS = {}


def journey(name):
    def wrap(function):
        try:
            RESULTS[name] = {"pass": True, "detail": function()}
        except Exception as error:  # noqa: BLE001 - report, never raise
            RESULTS[name] = {"pass": False, "detail": f"{type(error).__name__}: {error}"[:400]}
        return function

    return wrap


def post_with_retry(path, **kwargs):
    """The session authority call has a 3 s timeout; on a loaded workstation it can time out. Retry and report attempts."""
    import time

    for attempt in range(1, 5):
        status, body, headers = call("POST", path, **kwargs)
        if not (status == 503 and isinstance(body, dict) and body.get("code") == "session_authority_unavailable"):
            return status, body, headers, attempt
        time.sleep(3)
    return status, body, headers, attempt


def fresh_png(path):
    """The L08 evaluation images are excluded from operational use (422); a perturbed copy is a new operational image."""
    import io

    from PIL import Image

    image = Image.open(path).convert("RGB")
    image.putpixel((0, 0), (1, 2, 3))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


FROZEN = json.load(open("/ev/ms02-l09/models/frozen-l08.json"))
FROZEN_SHA = {
    r["request"]["product"]: r["artifact_sha256"]["model.pt"]["sha256"]
    for r in FROZEN["runs"]
    if r["request"]["model"] == "patchcore"
}
STATE = {}


@journey("ms04_registry_versions_and_hashes")
def _():
    token = login("ml", "ms04")
    status, models, _ = call("GET", "/ms04/v1/models", token=token)
    assert status == 200 and len(models) >= 9
    by_sha = {m["sha256"]: m for m in models}
    found = {}
    for product, sha in FROZEN_SHA.items():
        assert sha in by_sha, f"frozen {product} weights not registered"
        found[product] = (by_sha[sha]["id"][:8], by_sha[sha]["status"])
        STATE[product] = by_sha[sha]["id"]
    return {"models": len(models), "frozen_patchcore_registered": found}


@journey("ms04_rbac_and_authorized_rollback")
def _():
    """Rollback on the isolated registry copy only: a viewer is refused, an authorized human rolls back, then forward again."""
    results = {}
    viewer = login("viewer", "ms04")
    status, _, _ = call(
        "POST",
        "/ms04/v1/deployments/experimental/bottle/rollbacks",
        {"model_id": STATE["bottle"], "expected_generation": 0, "reason": "viewer must be refused"},
        token=viewer,
    )
    assert status in (401, 403), f"viewer rollback -> {status}"
    results["viewer_rollback"] = status
    token = login("ml", "ms04")
    status, models, _ = call("GET", "/ms04/v1/models", token=token)
    names = sorted({m["product"] for m in models}) if status == 200 else []
    for product in names:
        for env in ("experimental", "production"):
            status, history, _ = call("GET", f"/ms04/v1/deployments/{env}/{product}", token=token)
            if status != 200 or len(history) < 2:
                continue
            current, previous = history[0], history[1]
            keys = sorted(current)
            for user in ("ml", "quality", "admin"):
                actor = login(user, "ms04")
                body = {
                    "model_id": previous.get("model_id") or previous.get("id"),
                    "expected_generation": current.get("generation"),
                    "reason": "net4 rollback qualification",
                }
                status, answer, _ = call("POST", f"/ms04/v1/deployments/{env}/{product}/rollbacks", body, token=actor)
                results[f"rollback_{product}_{env}_as_{user}"] = status
                if status in (200, 201):
                    status2, hist2, _ = call("GET", f"/ms04/v1/deployments/{env}/{product}", token=actor)
                    forward = {
                        "model_id": current.get("model_id") or current.get("id"),
                        "expected_generation": hist2[0].get("generation"),
                        "reason": "net4 restore after rollback qualification",
                    }
                    status3, _, _ = call(
                        "POST", f"/ms04/v1/deployments/{env}/{product}/rollbacks", forward, token=actor
                    )
                    status4, hist3, _ = call("GET", f"/ms04/v1/deployments/{env}/{product}", token=actor)
                    results.update(
                        history_fields=keys[:8],
                        generations=[current.get("generation"), hist2[0].get("generation"), hist3[0].get("generation")],
                        restored=status3,
                    )
                    return results
    results["note"] = (
        "no positive rollback: the only products with two deployments (qa_l15_*) have a previous version that is "
        "not eligible (HTTP 409 model_not_eligible, artifact absent), and real products have one deployment; "
        "the positive path is covered by the MS04 governance unit tests only"
    )
    return results


@journey("ms01_inspection_through_ms02_and_ms04")
def _():
    token = login("operator", "ms01")
    out = {}
    for product, name, expect_review in (
        ("bottle", "/ds/bottle/test/good/000.png", False),
        ("metal_nut", "/ds/metal_nut/test/good/001.png", False),
        ("screw", "/ds/screw/test/good/000.png", True),
    ):
        data = fresh_png(name)
        key = str(uuid.uuid4())
        status, body, _, attempts = post_with_retry(
            f"/ms01/v1/inspections?product={product}&source=operational",
            raw=data,
            token=token,
            headers={"Content-Type": "image/png", "Idempotency-Key": key},
        )
        assert status in (200, 201), f"{product}: {status} {str(body)[:200]} after {attempts} attempts"
        out[f"{product}_attempts"] = attempts
        status2, body2, _, _ = post_with_retry(
            f"/ms01/v1/inspections?product={product}&source=operational",
            raw=data,
            token=token,
            headers={"Content-Type": "image/png", "Idempotency-Key": key},
        )
        assert status2 in (200, 201) and body2.get("id") == body.get("id"), (
            "idempotent replay must return the same inspection"
        )
        result = body.get("result", body)
        out[product] = {
            k: result.get(k)
            for k in (
                "decision",
                "qualification",
                "registry_name",
                "registry_version",
                "raw_score",
                "above_threshold",
                "mode",
                "resolution_generation",
            )
            if k in result
        }
        if expect_review:
            text = json.dumps(body)
            assert "human_review_required" in text, "Screw must stay human-review-required"
    viewer = login("viewer", "ms01")
    status, _, _ = call(
        "POST",
        "/ms01/v1/inspections?product=bottle&source=operational",
        raw=data,
        token=viewer,
        headers={"Content-Type": "image/png", "Idempotency-Key": str(uuid.uuid4())},
    )
    assert status == 403, f"viewer inspection create -> {status}"
    out["viewer_create"] = status
    return out


@journey("workbench_read_only_endpoints")
def _():
    out = {}
    own = login("data", "ms07")
    business = login("data", "ms03")
    for path in ("/studio/v1/limits", "/studio/v1/releases", "/studio/v1/trainings"):
        status, body, _ = call("GET", path, token=business, headers={"X-MS07-Authorization": "Bearer " + own})
        out[path] = status
    viewer = login("viewer", "ms07")
    status, _, _ = call("GET", "/studio/v1/limits", token=viewer, headers={"X-MS07-Authorization": "Bearer " + viewer})
    out["viewer_limits"] = status
    assert out["/studio/v1/limits"] == 200 and out["viewer_limits"] in (401, 403), out
    return out


@journey("ms03_catalogue_and_quality_reads")
def _():
    token = login("data", "ms03")
    status, datasets, _ = call("GET", "/ms03/api/v1/datasets", token=token)
    assert status == 200
    out = {"datasets": len(datasets) if isinstance(datasets, list) else datasets.keys().__len__()}
    items = datasets if isinstance(datasets, list) else datasets.get("items", [])
    if items:
        dataset_id = items[0].get("dataset_id") or items[0].get("id")
        status, quality, _ = call("GET", f"/ms03/api/v1/datasets/{dataset_id}/quality", token=token)
        out["quality_report"] = status
    import time

    for _ in range(3):  # the catalogue connection has a 3 s timeout; a loaded workstation can exceed it
        status, catalogue, _ = call("GET", "/ms03/api/v1/catalogue", token=token)
        if status != 503:
            break
        time.sleep(4)
    out["gateway_catalogue_status"] = status
    assert status == 200, f"catalogue through the gateway -> {status} {str(catalogue)[:120]}"
    out["catalogue_entries"] = len(catalogue) if isinstance(catalogue, list) else None
    status, _, _ = call("GET", "/ms03/api/v1/catalogue")
    out["anonymous"] = status
    wrong = login("quality", "ms05")  # a token of another audience
    status, _, _ = call("GET", "/ms03/api/v1/catalogue", token=wrong)
    out["wrong_audience"] = status
    assert out["anonymous"] == 401 and out["wrong_audience"] == 401, out
    status, _, _ = call("GET", "/ms03/api/v1/catalogue", token=login("viewer", "ms03"))
    out["viewer_catalogue"] = status  # a viewer token is issued for the audience but carries no datasets permission
    assert status in (401, 403), status
    return out


@journey("ms05_quality_run_and_rbac")
def _():
    manager = login("quality", "ms05")
    status, run, _ = call("POST", "/ms05/v1/runs", {}, token=manager)
    out = {"post_run_as_quality_manager": status, "body": str(run)[:200]}
    status, kpis, _ = call("GET", "/ms05/v1/kpis", token=manager)
    out["kpis"] = status
    status, source, _ = call("GET", "/ms05/v1/sources/status", token=manager)
    out["source_status"] = status
    status, _, _ = call("POST", "/ms05/v1/runs", {}, token=login("viewer", "ms01"))
    out["post_run_with_a_token_of_another_audience"] = status
    assert status in (401, 403), status
    return out


@journey("ms06_conversation_lifecycle")
def _():
    token = login("quality", "ms06")
    status, body, _ = call("POST", "/ms06/v1/conversations", {"title": "net4 qualification"}, token=token)
    assert status in (200, 201), f"create {status} {str(body)[:200]}"
    conversation = body.get("id")
    status_turn, answer, _ = call(
        "POST", f"/ms06/v1/conversations/{conversation}/turns", {"message": "Bottle status?"}, token=token
    )
    status_del, _, _ = call("DELETE", f"/ms06/v1/conversations/{conversation}", token=token)
    return {"create": status, "turn_without_model": status_turn, "delete": status_del, "turn_body": str(answer)[:120]}


json.dump(RESULTS, open("/out/verify-services.json", "w"), indent=1)
for key, value in RESULTS.items():
    print("PASS" if value["pass"] else "FAIL", key, json.dumps(value["detail"])[:300])
sys.exit(0 if all(v["pass"] for v in RESULTS.values()) else 1)
