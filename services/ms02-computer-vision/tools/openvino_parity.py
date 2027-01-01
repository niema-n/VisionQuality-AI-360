# ruff: noqa: E501
"""L15C.2C T3 - PyTorch CPU vs OpenVINO (FP32) parity, metrics, latency and peak RAM on the validation split.

Each backend runs in its own process (`--worker`) so peak working-set memory is not shared.
"""
from __future__ import annotations

import argparse
import json
import statistics
import subprocess
import sys
import time
from pathlib import Path

DS = Path("runs/l15c2/train/dataset")
YAML = Path("runs/l15c2/train/exploratory.yaml")
PT = Path("runs/l15c2/train/run/weights/best.pt")
OV = Path("runs/l15c2/train/run/weights/best_openvino_model")


def worker(backend: str, out: Path) -> None:
    import psutil
    from ultralytics import YOLO

    proc = psutil.Process()
    m = YOLO(str(PT if backend == "pytorch" else OV), task="detect")
    imgs = sorted((DS / "valid" / "images").glob("*.jpg"))
    for p in imgs[:5]:
        m.predict(str(p), imgsz=416, device="cpu", verbose=False)  # warm-up
    lat, dets = [], {}
    for p in imgs:
        t = time.perf_counter()
        r = m.predict(str(p), imgsz=416, device="cpu", conf=0.25, verbose=False)[0]
        lat.append((time.perf_counter() - t) * 1000)
        dets[p.name] = [[int(c), round(float(s), 5)] + [round(v, 3) for v in b] for c, s, b in zip(r.boxes.cls.tolist(), r.boxes.conf.tolist(), r.boxes.xyxy.tolist(), strict=True)]
    rss_pred = proc.memory_info().rss / 2**30
    v = m.val(data=str(YAML), split="val", imgsz=416, batch=4, device="cpu", workers=0, plots=False, verbose=False, project=str(out.parent.resolve()), name=f"val_{backend}", exist_ok=True)
    names = v.names
    lat.sort()
    res = {"backend": backend, "n_images": len(imgs), "lat_ms": {"p50": round(statistics.median(lat), 1), "p95": round(lat[int(len(lat) * 0.95) - 1], 1), "mean": round(statistics.fmean(lat), 1)},
           "rss_after_predict_gb": round(rss_pred, 3), "peak_rss_gb": round(getattr(proc.memory_info(), "peak_wset", proc.memory_info().rss) / 2**30, 3),
           "overall": {"precision": float(v.box.mp), "recall": float(v.box.mr), "map50": float(v.box.map50), "map50_95": float(v.box.map)},
           "per_class": {names[int(c)]: {"map50": float(v.box.ap50[i]), "map50_95": float(v.box.ap[i])} for i, c in enumerate(v.box.ap_class_index)}, "detections": dets}
    out.write_text(json.dumps(res), encoding="utf-8")


def iou(a, b):
    iw, ih = max(0.0, min(a[2], b[2]) - max(a[0], b[0])), max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    i = iw * ih
    u = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - i
    return i / u if u > 0 else 0.0


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=Path("runs/l15c2/openvino"))
    ap.add_argument("--worker")
    ap.add_argument("--file", type=Path)
    a = ap.parse_args()
    if a.worker:
        worker(a.worker, a.file)
        return
    a.out.mkdir(parents=True, exist_ok=True)
    res = {}
    for be in ("pytorch", "openvino"):
        f = a.out / f"{be}.json"
        subprocess.run([sys.executable, __file__, "--worker", be, "--file", str(f)], check=True)
        res[be] = json.loads(f.read_text(encoding="utf-8"))
    p, o = res["pytorch"]["detections"], res["openvino"]["detections"]
    tot_p = tot_o = matched = same_cls = 0
    ds, bd = [], []
    only_p = only_o = 0
    for k in p:
        pp, oo = p[k], o.get(k, [])
        tot_p += len(pp)
        tot_o += len(oo)
        used = set()
        for d in sorted(pp, key=lambda d: -d[1]):
            best, bj = 0.0, None
            for j, e in enumerate(oo):
                if j in used:
                    continue
                v = iou(d[2:], e[2:])
                if v > best:
                    best, bj = v, j
            if bj is not None and best >= 0.5:
                used.add(bj)
                matched += 1
                same_cls += d[0] == oo[bj][0]
                ds.append(abs(d[1] - oo[bj][1]))
                bd.append(best)
            else:
                only_p += 1
        only_o += len(oo) - len(used)
    parity = {"detections_pytorch": tot_p, "detections_openvino": tot_o, "matched_iou_ge_0.5": matched, "same_class_among_matched": same_cls, "only_pytorch": only_p, "only_openvino": only_o,
              "max_abs_conf_diff": round(max(ds), 5) if ds else None, "median_abs_conf_diff": round(statistics.median(ds), 6) if ds else None, "min_box_iou": round(min(bd), 4) if bd else None}
    summary = {be: {k: v for k, v in r.items() if k != "detections"} for be, r in res.items()} | {"parity": parity}
    (a.out / "parity.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
