# ruff: noqa
import json, hashlib, sys, time, statistics
from pathlib import Path
sys.path.insert(0, "/g")
from gw import call, login
N = int(sys.argv[1]) if len(sys.argv) > 1 else 20
freeze = json.loads(Path("/ev/ms02-l09/models/frozen-l08.json").read_bytes())
out = {}
token = login("operator", "ms02"); t0 = time.time()
for product in ("bottle", "metal_nut", "screw"):
    (entry,) = [r for r in freeze["runs"] if r["request"]["product"] == product and r["request"]["model"] == "patchcore"]
    l07 = Path("/ev/ms04-l07")
    rows = json.loads((l07 / "cohorts" / product / "cohort.json").read_bytes())["cohorts"]["validation"][:N]
    (ref_file,) = (l07 / "runs" / product / "patchcore").glob(f"*/{entry['run_id']}/validation.json")
    ref = {r["image_id"]: r for r in json.loads(ref_file.read_bytes())}
    dev, agree, wall, inf = [], 0, [], []
    retries = 0
    for row in rows:
        data = (Path("/ds") / product / row["relative_image_path"]).read_bytes()
        assert hashlib.sha256(data).hexdigest() == row["image_sha256"]
        for attempt in range(3):
            if time.time() - t0 > 240: token = login("operator", "ms02"); t0 = time.time()
            s = time.perf_counter()
            st, body, _ = call("POST", f"/ms02/v1/products/{product}/analyses", raw=data, token=token, headers={"Content-Type": "image/png"})
            w = 1000 * (time.perf_counter() - s)
            if st == 200: break
            retries += 1
        assert st == 200, (product, st, str(body)[:120])
        wall.append(w); inf.append(body["inference_ms"])
        e = ref[row["image_id"]]
        dev.append(abs(body["raw_score"] - e["score"])); agree += body["above_threshold"] == e["alert"]
        if product == "screw": assert body["decision"] == "human_review_required" and body["qualification"] == "predictive_no_go"
    q = lambda v, p: sorted(v)[min(len(v) - 1, int(p * len(v)))]
    out[product] = dict(n=len(rows), max_score_error=max(dev), alert_agreement=agree, retries=retries,
                        p50_ms=statistics.median(inf), p95_ms=q(inf, .95), http_p50_ms=statistics.median(wall), http_p95_ms=q(wall, .95))
print(json.dumps(out, indent=1))
