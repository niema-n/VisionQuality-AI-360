"""Run inside an image: score fixed fixtures with frozen artefacts and write a JSON report.

Usage (inside the container): python compare_envs.py OUT.json
Mounts expected: /bm (benchmark/), /ev (evidence, read-only), /ds (datasets, read-only).
"""

import hashlib
import json
import os
import platform
import statistics
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, "/bm")
import torch  # noqa: E402
from models import Baseline, DeepCandidate  # noqa: E402

SIZE, PER_CLASS = 256, 4
FROZEN = json.load(open("/ev/ms02-l09/models/frozen-l08.json"))
PATCH = FROZEN["configuration"]["models"]["patchcore"]
PADIM = FROZEN["configuration"]["models"]["padim"]


def fixtures(product):
    root = Path("/ds") / product / "test"
    out = []
    for cls in sorted(p for p in root.iterdir() if p.is_dir()):
        if cls.name in ("contamination",):
            continue
        files = sorted(cls.glob("*.png"))[: PER_CLASS if cls.name == "good" else 1]
        out += [(cls.name, f) for f in files]
    return out


def pixels(path):
    with Image.open(path) as im:
        return np.array(im.convert("RGB").resize((SIZE, SIZE), Image.Resampling.BILINEAR))


def timed(fn):
    for _ in range(2):
        fn()
    runs = []
    for _ in range(int(os.environ.get("CMP_RUNS", "5"))):
        t = time.perf_counter()
        fn()
        runs.append((time.perf_counter() - t) * 1000)
    return statistics.median(runs)


def main(out):
    torch.set_num_threads(4)
    torch.set_num_interop_threads(1)
    torch.use_deterministic_algorithms(True)
    import anomalib

    report = {
        "anomalib": anomalib.__version__,
        "torch": torch.__version__,
        "python": platform.python_version(),
        "items": [],
    }
    thresholds = {
        r["request"]["product"]: r["threshold"] for r in FROZEN["runs"] if r["request"]["model"] == "patchcore"
    }
    maps = {}
    jobs = []
    for product in ("bottle", "metal_nut", "screw"):
        jobs.append(("patchcore-frozen", product, "patchcore", PATCH, Path(f"/ev/ms02-l09/models/{product}.pt")))
        for kind, settings in (("patchcore", PATCH), ("padim", PADIM)):
            for p in sorted(Path(f"/ev/ms04-l07/runs/{product}/{kind}").glob("*/*/model.pt")):
                jobs.append((f"{kind}-ms04", product, kind, settings, p))
        for p in sorted(Path(f"/ev/ms04-l07/runs/{product}/baseline").glob("*/*/model.joblib")):
            jobs.append(("knn-baseline", product, "baseline", None, p))
    only = os.environ.get("CMP_ONLY")
    for label, product, kind, settings, path in jobs:
        if only and only not in f"{label}/{path}":
            continue
        sha = hashlib.sha256(path.read_bytes()).hexdigest()
        item = {
            "label": label,
            "product": product,
            "artefact": str(path.relative_to("/ev")),
            "sha256": sha,
            "images": [],
        }
        try:
            if kind == "baseline":
                model = Baseline(FROZEN["configuration"]["models"]["baseline"])
                model.load(path)

                def run(px, model=model):
                    return model.score(px), None
            else:
                model = DeepCandidate(kind, settings, Path("/tmp"))
                model.load(path)

                def run(px, model=model):
                    r = model.predict(px)
                    amap = r.anomaly_map.numpy().astype(np.float32) if r.anomaly_map is not None else None
                    return float(r.pred_score.reshape(-1)[0]), amap

            item["loaded"] = True
        except Exception as exc:  # report, never mask
            item["loaded"] = False
            item["error"] = f"{type(exc).__name__}: {str(exc)[:200]}"
            report["items"].append(item)
            continue
        px0 = None
        for cls, f in fixtures(product):
            px = pixels(f)
            px0 = px if px0 is None else px0
            score, amap = run(px)
            key = f"{label}|{item['artefact']}|{cls}/{f.name}"
            if amap is not None:
                maps[key] = amap.reshape(-1)
            item["images"].append(
                {
                    "image": f"{cls}/{f.name}",
                    "score": score,
                    "map_sha256": hashlib.sha256(amap.tobytes()).hexdigest() if amap is not None else None,
                    "decision": (score >= thresholds[product]) if label == "patchcore-frozen" else None,
                }
            )
        item["median_ms"] = round(timed(lambda px0=px0: run(px0)), 2)
        report["items"].append(item)
    json.dump(report, open(out, "w"), indent=1)
    np.savez_compressed(str(out).replace(".json", "-maps.npz"), **{k.replace("/", "~"): v for k, v in maps.items()})
    print("items", len(report["items"]), "loaded", sum(i["loaded"] for i in report["items"]))


main(sys.argv[1])
