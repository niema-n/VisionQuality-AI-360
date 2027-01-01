"""DEP.3C.B controlled drift in an isolated qualification stack (run inside the gateway; phases: reference | shift | resolve).

reference: more bottle inspections of the public test split, then an MS05 baseline.  shift: inspections of the same images
darkened (brightness x0.45) = a controlled covariate shift of the input distribution.  resolve: the quality manager
re-baselines on the new distribution (the human decision that closes a drift signal).  Nothing here touches a model or a threshold.
"""
# ruff: noqa: E501

import io
import json
import sys
import time
import uuid

sys.path.insert(0, "/g")
from gw import call, login  # noqa: E402
from PIL import Image, ImageEnhance  # noqa: E402

PHASE = sys.argv[1]
SOURCES = [f"/ds/bottle/test/{kind}/{i:03d}.png" for kind in ("good", "broken_large", "broken_small") for i in range(20)]


def png(path, factor, salt):
    image = Image.open(path).convert("RGB")
    if factor != 1.0:
        image = ImageEnhance.Brightness(image).enhance(factor)
    image.putpixel((0, 0), (salt % 251, 7, 9))  # a distinct operational image (evaluation images are refused)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def inspect(operator, data):
    key = str(uuid.uuid4())
    for _ in range(4):
        status, body, _h = call("POST", "/ms01/v1/inspections?product=bottle&source=operational", raw=data, token=operator, headers={"Content-Type": "image/png", "Idempotency-Key": key})
        if status in (200, 201):
            return body
        time.sleep(3)
    raise AssertionError(f"inspection {status} {str(body)[:160]}")


def cycle(manager):
    status, run, _h = call("POST", "/ms05/v1/runs", {}, token=manager)
    assert status == 202, status
    for _ in range(30):
        time.sleep(5)
        _s, runs, _h = call("GET", "/ms05/v1/runs", token=manager)
        mine = [r for r in runs if r["id"] == run["id"]]
        if mine and mine[0]["status"] in {"succeeded", "failed", "partial"}:
            return mine[0]["status"]
    return "timeout"


operator, manager = login("operator", "ms01"), login("quality", "ms05")
out = {"phase": PHASE}
if PHASE == "reference":
    for i, path in enumerate(SOURCES[:30]):
        inspect(operator, png(path, 1.0, 100 + i))
elif PHASE == "baseline":  # MS05 only knows the facts after a cycle: the baseline is taken once they are synchronised
    status, baseline, _h = call("POST", "/ms05/v1/baselines", {"product": "bottle", "source": "operational", "limit": 40, "note": "DEP3C qualification baseline (isolated stack)"}, token=manager)
    out["baseline"] = {"status": status, "records": len(baseline.get("record_ids", [])) if isinstance(baseline, dict) else str(baseline)[:200]}
elif PHASE == "shift":
    for i, path in enumerate(SOURCES[:36]):
        inspect(operator, png(path, 0.45, 150 + i))
elif PHASE == "return":  # back to the initial distribution: no re-baselining, the sliding window moves on its own
    for i, path in enumerate(SOURCES[:30] + SOURCES[:10]):  # same mix of images as the reference
        inspect(operator, png(path, 1.0, 5 + i * 3))
elif PHASE == "resolve":
    status, baseline, _h = call("POST", "/ms05/v1/baselines", {"product": "bottle", "source": "operational", "limit": 40, "note": "DEP3C re-baseline after the reviewed shift"}, token=manager)
    out["baseline"] = {"status": status, "records": len(baseline.get("record_ids", [])) if isinstance(baseline, dict) else str(baseline)[:200]}
out["cycle"] = cycle(manager)
status, reports, _h = call("GET", "/ms05/v1/drift-reports", token=manager)
latest = [r for r in reports if r.get("product") == "bottle"][:1]
out["drift_report"] = {k: latest[0].get(k) for k in ("status", "dataset_drift", "share", "created_at")} if latest else None
if latest:
    out["drift_report"].update({k: (latest[0].get("result") or latest[0].get("details") or {}).get(k) for k in ("dataset_drift", "share")})
print(json.dumps(out, indent=1)[:1200])
