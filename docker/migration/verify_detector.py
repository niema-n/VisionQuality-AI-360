# ruff: noqa: E501
"""L15C.2D - the exploratory detector through the REAL gateway, JWT and MS02 (run with docker/migration/qualify_main.py).

  VQ_QUALIFY_OUT=evidence/l15c2d python docker/migration/qualify_main.py docker/migration/verify_detector.py

Uses the 40-image SIMULATION pack (local dataset images, not a physical capture; some of them may belong to the training
bundle, so nothing here measures generalisation). Checks authentication, RBAC, revocation, input limits, concurrency,
latency/throughput and that the anomaly endpoints still answer. Passwords are read from mounted files, never printed.
"""

import io
import json
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image

sys.path.insert(0, "/g")
from gw import call, login  # noqa: E402

PACK = Path("/ds/external/_simulation/pack")
RESULTS = {}


def journey(name):
    def wrap(function):
        try:
            RESULTS[name] = {"pass": True, "detail": function()}
        except Exception as error:  # noqa: BLE001 - report, never raise
            RESULTS[name] = {"pass": False, "detail": f"{type(error).__name__}: {error}"[:500]}
        return function

    return wrap


def png(path):
    out = io.BytesIO()
    Image.open(path).convert("RGB").save(out, "PNG")
    return out.getvalue()


def detect(token, data, query="", content_type="image/png"):
    return call("POST", "/ms02/v1/detections" + query, raw=data, token=token, headers={"Content-Type": content_type})


manifest = json.loads((PACK / "simulation_pack.json").read_text())
assert manifest["simulation"] is True
images = [(i["file"], i["expected_class"], png(PACK / i["file"])) for i in manifest["images"]]
tokens = {}


@journey("authentication_and_rbac")
def _():
    tokens["operator"] = login("operator", "ms02")
    tokens["viewer"] = login("viewer", "ms02")
    name, expected, data = images[0]
    ok = detect(tokens["operator"], data)
    anonymous = detect(None, data)
    garbage = detect("not.a.jwt", data)
    viewer = detect(tokens["viewer"], data)
    assert ok[0] == 200, ok[:2]
    assert anonymous[0] == 401 and garbage[0] == 401, (anonymous[0], garbage[0])
    assert viewer[0] == 403, viewer[0]  # a read-only account may not create analyses
    body = ok[1]
    assert body["status"] == "exploratory_not_promoted" and body["promoted"] is False
    return {"operator": 200, "anonymous": 401, "garbage_token": 401, "viewer_read_only": 403, "weights_sha256": body["weights_sha256"][:16]}


@journey("input_limits")
def _():
    token = tokens["operator"]
    data = images[0][2]
    results = {
        "not_png": detect(token, b"GIF89a....", content_type="image/png")[0],
        "wrong_media_type": detect(token, data, content_type="image/jpeg")[0],
        "confidence_too_high": detect(token, data, "?confidence=0.99")[0],
        "confidence_not_a_number": detect(token, data, "?confidence=abc")[0],
        "oversize_9_mib": detect(token, b"\x89PNG\r\n\x1a\n" + b"0" * (9 * 2**20))[0],
        "wrong_method": call("GET", "/ms02/v1/detections", token=token)[0],
    }
    assert results["not_png"] == 422 and results["wrong_media_type"] == 415, results
    assert results["confidence_too_high"] == 422 and results["confidence_not_a_number"] == 422, results
    assert results["oversize_9_mib"] in {400, 413}, results
    assert results["wrong_method"] in {404, 405}, results
    return results


@journey("simulation_pack_through_gateway")
def _():
    token = tokens["operator"]
    for _, _, data in images[:3]:
        detect(token, data)  # warm-up
    trips, rows, wall = [], [], time.perf_counter()
    for name, expected, data in images:
        started = time.perf_counter()
        status, body, _ = detect(token, data)
        trips.append((time.perf_counter() - started) * 1000)
        assert status == 200, (name, status, body)
        top = max(body["detections"], key=lambda d: d["confidence"], default=None)
        rows.append({"file": name, "expected": expected, "n": len(body["detections"]), "top": top and top["label"], "ms02_ms": round(body["inference_ms"], 1)})
    wall = time.perf_counter() - wall
    trips.sort()
    pick = lambda q: round(trips[min(len(trips) - 1, int(len(trips) * q))], 1)  # noqa: E731
    classes = sorted({r["expected"] for r in rows})
    return {"images": len(rows), "round_trip_ms": {"p50": pick(0.5), "p95": pick(0.95), "p99": pick(0.99), "max": round(trips[-1], 1)},
            "ms02_inference_ms_median": round(statistics.median(r["ms02_ms"] for r in rows), 1), "throughput_img_s": round(len(rows) / wall, 2),
            "images_with_no_detection": sum(1 for r in rows if r["n"] == 0), "top_label_equals_expected": sum(1 for r in rows if r["top"] == r["expected"]),
            "by_expected_class": {c: {"images": sum(1 for r in rows if r["expected"] == c), "top_equals": sum(1 for r in rows if r["expected"] == c and r["top"] == c)} for c in classes},
            "note": "simulation pack: local dataset images, some possibly in the training bundle; not a generalisation measure"}


@journey("concurrency_is_bounded_not_failing")
def _():
    token = tokens["operator"]
    data = images[1][2]
    with ThreadPoolExecutor(8) as pool:
        statuses = [r[0] for r in pool.map(lambda _: detect(token, data), range(16))]
    counts = {str(s): statuses.count(s) for s in sorted(set(statuses))}
    assert set(statuses) <= {200, 429, 503}, counts  # capacity refusals are fine, 5xx crashes are not
    assert 200 in statuses, counts
    return counts


@journey("anomaly_models_not_regressed")
def _():
    token = tokens["operator"]
    status, body, _ = call("GET", "/ms02/v1/models", token=token)
    assert status == 200, status
    products = {m["product"]: (m["model"], m["available"], m["qualification"]) for m in body}
    assert products.get("screw", (None, None, None))[2] == "predictive_no_go" or "screw" not in products, products
    return {"catalogue": products}


@journey("revocation_behaves_like_the_existing_analyses")
def _():
    """MS02 verifies the access JWT statelessly (signature, audience, expiry), for analyses and detections alike: a revoked
    session stops at the next refresh, so the residual window is the access-token lifetime. The detector must not differ."""
    import base64

    token = login("operator", "ms02")
    payload = json.loads(base64.urlsafe_b64decode(token.split(".")[1] + "=="))
    ttl = payload["exp"] - payload["iat"]
    assert detect(token, images[2][2])[0] == 200
    ms07 = login("operator", "ms07")
    sessions = call("GET", "/ms07/v1/sessions", token=ms07)
    assert sessions[0] == 200, sessions[0]
    ours = [s for s in sessions[1] if s.get("audience") == "vq360-ms02" and not s.get("revoked_at")]
    assert ours, "no active ms02 session found"
    killed = sum(1 for s in ours if call("DELETE", f"/ms07/v1/sessions/{s['id']}", token=ms07)[0] in {200, 204})
    time.sleep(1)
    after_detect = detect(token, images[2][2])[0]
    after_models = call("GET", "/ms02/v1/models", token=token)[0]
    assert after_detect == after_models, (after_detect, after_models)
    return {"access_token_ttl_s": ttl, "sessions_revoked": killed, "status_detections_after_revocation": after_detect, "status_existing_endpoint_after_revocation": after_models}


Path("/out").mkdir(exist_ok=True)
Path("/out/verify-detector.json").write_text(json.dumps(RESULTS, indent=1))
print(json.dumps({k: v["pass"] for k, v in RESULTS.items()}))
sys.exit(0 if all(v["pass"] for v in RESULTS.values()) else 1)
