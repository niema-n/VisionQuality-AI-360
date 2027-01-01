# ruff: noqa: E501
"""L15C.2C T5 - the isolated MS02 detector module (NumPy decode + OpenVINO runtime) against Ultralytics-on-OpenVINO."""
from __future__ import annotations

import importlib.util
import json
import statistics
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("ms02_detection", ROOT / "src/ms02_vision/detection.py")
det_mod = importlib.util.module_from_spec(spec)
sys.modules["ms02_detection"] = det_mod
spec.loader.exec_module(det_mod)


def iou(a, b):
    iw, ih = max(0, min(a[2], b[2]) - max(a[0], b[0])), max(0, min(a[3], b[3]) - max(a[1], b[1]))
    i = iw * ih
    return i / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - i)


def main() -> None:
    model = Path("runs/l15c2/train/run/weights/best_openvino_model")
    ref = json.loads(Path("runs/l15c2/openvino/openvino.json").read_text(encoding="utf-8"))["detections"]
    det = det_mod.OpenVinoDetector(model)
    n = matched = same = only_ours = only_ref = 0
    cd, lat = [], []
    for name, rd in ref.items():
        img = np.asarray(Image.open(f"runs/l15c2/train/dataset/valid/images/{name}").convert("RGB"))
        t = time.perf_counter()
        out = det.detect(img)
        lat.append((time.perf_counter() - t) * 1000)
        used = set()
        for o in out:
            best, bj = 0.0, None
            for j, r in enumerate(rd):
                if j not in used and (v := iou(o.bbox_xyxy, r[2:])) > best:
                    best, bj = v, j
            if bj is not None and best >= 0.5:
                used.add(bj)
                matched += 1
                same += det.names[rd[bj][0]] == o.label
                cd.append(abs(o.confidence - rd[bj][1]))
            else:
                only_ours += 1
        only_ref += len(rd) - len(used)
        n += len(out)
    lat.sort()
    res = {"images": len(ref), "module_detections": n, "ultralytics_openvino_detections": sum(len(v) for v in ref.values()), "matched_iou_ge_0.5": matched,
           "same_class": int(same), "only_module": only_ours, "only_ultralytics": only_ref, "max_abs_conf_diff": round(max(cd), 4), "median_abs_conf_diff": round(statistics.median(cd), 5),
           "module_latency_ms": {"p50": round(statistics.median(lat), 1), "p95": round(lat[int(len(lat) * 0.95) - 1], 1)}}
    Path("runs/l15c2/openvino/detector_module_parity.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
    print(json.dumps(res))


if __name__ == "__main__":
    main()
