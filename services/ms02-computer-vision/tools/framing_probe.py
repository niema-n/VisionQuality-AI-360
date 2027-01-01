# ruff: noqa: E501
"""L15C.3 T4 - does cropping to a detector box keep a full-frame anomaly model honest? Probe on TRAIN-good images only.

  docker run --rm --network none -v <repo>:/repo:ro -v <out>:/out --entrypoint python vq360-ms02:net8 /repo/services/ms02-computer-vision/tools/framing_probe.py
"""
import io
import json
import sys
from pathlib import Path

sys.path[:0] = ["/repo/services/ms02-computer-vision", "/repo/services/ms02-computer-vision/src", "/repo/services/ms02-computer-vision/benchmark"]
from PIL import Image  # noqa: E402

from ms02_vision.application import Vision  # noqa: E402
from ms02_vision.model_store import ModelStore, configure_cpu  # noqa: E402
from ms02_vision.settings import Settings  # noqa: E402

configure_cpu(4)
settings = Settings(model_dir=Path("/repo/evidence/ms02-l09/models"))
vision = Vision(settings, ModelStore(settings.model_dir, 2))


def score(product, image):
    out = io.BytesIO()
    image.save(out, "PNG")
    r = vision.analyze(product, out.getvalue(), False)
    return round(r["raw_score"], 3), round(r["image_threshold"], 3), r["decision"]


rows = []
for product, folder, count in (("metal_nut", "metal_nut", 8), ("bottle", "bottle", 6)):
    for path in sorted(Path(f"/repo/datasets/{folder}/train/good").glob("*.png"))[:count]:
        image = Image.open(path).convert("RGB")
        w, h = image.size
        row = {"product": product, "image": path.name}
        for name, (x0, y0, x1, y1) in {"full_frame": (0, 0, 1, 1), "crop_90pct": (.05, .05, .95, .95), "crop_70pct": (.15, .15, .85, .85), "crop_50pct": (.25, .25, .75, .75)}.items():
            s, thr, decision = score(product, image.crop((round(w * x0), round(h * y0), round(w * x1), round(h * y1))))
            row[name] = {"score": s, "alert": decision == "experimental_anomaly"}
        row["threshold"] = thr
        rows.append(row)
summary = {}
for product in ("metal_nut", "bottle"):
    rs = [r for r in rows if r["product"] == product]
    summary[product] = {k: {"alerts": sum(r[k]["alert"] for r in rs), "n": len(rs), "median_score": sorted(r[k]["score"] for r in rs)[len(rs) // 2]} for k in ("full_frame", "crop_90pct", "crop_70pct", "crop_50pct")} | {"threshold": rs[0]["threshold"]}
Path("/out").mkdir(exist_ok=True)
Path("/out/framing_probe.json").write_text(json.dumps({"summary": summary, "rows": rows}, indent=1))
print(json.dumps(summary))
