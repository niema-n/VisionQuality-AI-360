"""Controlled inspection campaign through the gateway (run inside its namespace; see dep2b-503.md).

Same models, same images, same parameters on every run. Per request: product, HTTP status, error code, wall time.
Warm-up requests (first WARMUP per product) are reported apart from the measured ones. Prints one JSON document.
  campaign.py <label> [per_product=10] [warmup=2]
"""

import io
import json
import statistics
import sys
import time
import uuid
from pathlib import Path

sys.path.insert(0, "/g")
from gw import call, login  # noqa: E402
from PIL import Image  # noqa: E402

LABEL = sys.argv[1] if len(sys.argv) > 1 else "campaign"
COUNT = int(sys.argv[2]) if len(sys.argv) > 2 else 10
WARMUP = int(sys.argv[3]) if len(sys.argv) > 3 else 2
PRODUCTS = ("bottle", "metal_nut", "screw")


def image_bytes(path):
    image = Image.open(path).convert("RGB")
    image.putpixel((0, 0), (1, 2, 3))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def percentile(values, q):
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(q * (len(ordered) - 1)))] if ordered else None


rows, token, issued = [], None, 0.0
started = time.perf_counter()
for product in PRODUCTS:
    files = sorted(Path(f"/ds/{product}/test/good").glob("*.png"))[: COUNT + WARMUP]
    for index, path in enumerate(files):
        if token is None or time.time() - issued > 240:
            token, issued = login("operator", "ms01"), time.time()
        data = image_bytes(path)
        began = time.perf_counter()
        status, body, _ = call(
            "POST",
            f"/ms01/v1/inspections?product={product}&source=operational",
            raw=data,
            token=token,
            headers={"Content-Type": "image/png", "Idempotency-Key": str(uuid.uuid4())},
        )
        wall = 1000 * (time.perf_counter() - began)
        code = body.get("code") if isinstance(body, dict) else None
        result = (body.get("result", body) if isinstance(body, dict) else {}) or {}
        rows.append(
            {
                "product": product,
                "n": index,
                "warmup": index < WARMUP,
                "status": status,
                "code": code,
                "wall_ms": round(wall, 1),
                "inference_ms": result.get("inference_ms") if isinstance(result, dict) else None,
            }
        )
elapsed = time.perf_counter() - started
measured = [r for r in rows if not r["warmup"]]
ok = [r["wall_ms"] for r in measured if r["status"] in (200, 201)]
summary = {
    "label": LABEL,
    "requests": len(rows),
    "measured": len(measured),
    "errors": {
        str(k): sum(1 for r in measured if r["status"] == k)
        for k in {r["status"] for r in measured if r["status"] not in (200, 201)}
    },
    "error_rate": round(sum(1 for r in measured if r["status"] not in (200, 201)) / max(1, len(measured)), 3),
    "p50_ms": round(statistics.median(ok), 1) if ok else None,
    "p95_ms": round(percentile(ok, 0.95), 1) if ok else None,
    "p99_ms": round(percentile(ok, 0.99), 1) if ok else None,
    "max_ms": round(max(ok), 1) if ok else None,
    "throughput_rps": round(len(rows) / elapsed, 3),
    "warmup_p50_ms": round(statistics.median([r["wall_ms"] for r in rows if r["warmup"]]), 1),
    "seconds": round(elapsed, 1),
}
print(json.dumps({"summary": summary, "rows": rows}))
