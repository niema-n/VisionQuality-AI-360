# ruff: noqa: E501
"""L15C.2C T1 - error analysis of the exploratory YOLO detector on the validation split.

Reuses the trained weights, makes no training. Produces per-class FP/FN lists (with source and box
geometry) and a size-only baseline measuring how much of the class is predictable from the box alone.
"""
from __future__ import annotations

import argparse
import csv
import json
import statistics
from collections import Counter, defaultdict
from pathlib import Path

NAMES = ["Bolt", "Nut", "Screw", "Washer"]


def iou(a, b):
    ax1, ay1, ax2, ay2 = a[0] - a[2] / 2, a[1] - a[3] / 2, a[0] + a[2] / 2, a[1] + a[3] / 2
    bx1, by1, bx2, by2 = b[0] - b[2] / 2, b[1] - b[3] / 2, b[0] + b[2] / 2, b[1] + b[3] / 2
    iw, ih = max(0.0, min(ax2, bx2) - max(ax1, bx1)), max(0.0, min(ay2, by2) - max(ay1, by1))
    inter = iw * ih
    u = a[2] * a[3] + b[2] * b[3] - inter
    return inter / u if u > 0 else 0.0


def match(gts, preds, thr=0.5):
    """Greedy by confidence. gts: [(cls, box)], preds: [(cls, conf, box)]. Returns tp, fn, fp lists of indices."""
    used, res = set(), {}
    for pi in sorted(range(len(preds)), key=lambda i: -preds[i][1]):
        best, bj = 0.0, None
        for gj, g in enumerate(gts):
            if gj in used:
                continue
            v = iou(preds[pi][2], g[1])
            if v > best:
                best, bj = v, gj
        if bj is not None and best >= thr:
            used.add(bj)
            res[pi] = (bj, best)
    return res, used


def size_baseline(rows):
    """Nearest-centroid on (log area, log aspect) fitted on train boxes: accuracy of guessing class from the box only."""
    import math

    def feat(r):
        return (math.log(max(r["w"] * r["h"], 1e-9)), math.log(max(r["w"], 1e-9) / max(r["h"], 1e-9)))

    return feat


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--weights", type=Path, default=Path("runs/l15c2/train/run/weights/best.pt"))
    ap.add_argument("--dataset", type=Path, default=Path("runs/l15c2/train/dataset"))
    ap.add_argument("--out", type=Path, default=Path("runs/l15c2/analysis"))
    ap.add_argument("--conf", type=float, default=0.25)
    a = ap.parse_args()
    import math

    from ultralytics import YOLO

    a.out.mkdir(parents=True, exist_ok=True)
    src = {}
    with open(a.dataset / "groups.csv", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            src[Path(r["image"]).name] = r["source"]

    def labels(split):
        out = {}
        for p in sorted((a.dataset / split / "labels").glob("*.txt")):
            out[p.stem] = [(int(x[0]), tuple(map(float, x[1:5]))) for x in (ln.split() for ln in p.read_text().splitlines() if ln.strip())]
        return out

    # size-only baseline: centroids fitted on TRAIN boxes, evaluated on VAL boxes
    def feats(b):
        return (math.log(max(b[2] * b[3], 1e-9)), math.log(max(b[2], 1e-9) / max(b[3], 1e-9)))

    tr = defaultdict(list)
    for boxes in labels("train").values():
        for c, b in boxes:
            tr[c].append(feats(b))
    cen = {c: tuple(statistics.fmean(v[i] for v in vs) for i in (0, 1)) for c, vs in tr.items()}
    sd = {c: tuple(statistics.pstdev(v[i] for v in vs) or 1.0 for i in (0, 1)) for c, vs in tr.items()}
    val = labels("valid")
    conf_size = Counter()
    for boxes in val.values():
        for c, b in boxes:
            f = feats(b)
            pred = min(cen, key=lambda k: sum(((f[i] - cen[k][i]) / sd[k][i]) ** 2 for i in (0, 1)))
            conf_size[(c, pred)] += 1
    n_val = sum(conf_size.values())
    size_acc = sum(v for (c, p), v in conf_size.items() if c == p) / n_val

    m = YOLO(str(a.weights))
    imgs = sorted((a.dataset / "valid" / "images").glob("*.jpg"))
    fn_rows, fp_rows, tp_rows = [], [], []
    for r in m.predict([str(p) for p in imgs], imgsz=416, device="cpu", conf=a.conf, verbose=False, stream=True):
        stem = Path(r.path).stem
        gts = val.get(stem, [])
        preds = [(int(c), float(s), tuple(b)) for c, s, b in zip(r.boxes.cls.tolist(), r.boxes.conf.tolist(), r.boxes.xywhn.tolist(), strict=True)]
        res, used = match([(c, b) for c, b in gts], preds)
        s = src.get(Path(r.path).name, "?")
        for gj, (c, b) in enumerate(gts):
            row = {"image": Path(r.path).name, "source": s, "cls": NAMES[c], "w": round(b[2], 4), "h": round(b[3], 4), "area": round(b[2] * b[3], 5), "aspect": round(b[2] / max(b[3], 1e-9), 3)}
            if gj not in used:
                # any prediction of another class overlapping?
                ov = [(NAMES[p[0]], iou(p[2], b)) for p in preds if iou(p[2], b) >= 0.3]
                row["overlapping_other"] = ";".join(f"{n}:{v:.2f}" for n, v in ov)
                fn_rows.append(row)
            else:
                pi = next(i for i, (j, _) in res.items() if j == gj)
                row["pred"] = NAMES[preds[pi][0]]
                row["conf"] = round(preds[pi][1], 3)
                tp_rows.append(row)
        for pi, p in enumerate(preds):
            if pi not in res:
                best = max((iou(p[2], g[1]) for g in gts), default=0.0)
                fp_rows.append({"image": Path(r.path).name, "source": s, "pred": NAMES[p[0]], "conf": round(p[1], 3), "w": round(p[2][2], 4), "h": round(p[2][3], 4), "best_iou_any_gt": round(best, 2), "n_gt_in_image": len(gts)})
    for name, rows in (("false_negatives", fn_rows), ("false_positives", fp_rows)):
        if rows:
            with open(a.out / f"{name}.csv", "w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=list(rows[0]))
                w.writeheader()
                w.writerows(rows)

    def stats(rows, key):
        v = [r[key] for r in rows]
        return {"n": len(v), "median": round(statistics.median(v), 4), "p10": round(sorted(v)[int(len(v) * 0.1)], 4), "p90": round(sorted(v)[int(len(v) * 0.9) - 1], 4)} if v else {"n": 0}

    rep = {"conf": a.conf, "weights": str(a.weights), "n_val_boxes": n_val, "size_only_accuracy_on_val": round(size_acc, 4), "size_only_confusion": {f"{NAMES[c]}->{NAMES[p]}": v for (c, p), v in sorted(conf_size.items())}, "per_class": {}}
    for cn in NAMES:
        fn = [r for r in fn_rows if r["cls"] == cn]
        tp = [r for r in tp_rows if r["cls"] == cn]
        fp = [r for r in fp_rows if r["pred"] == cn]
        rep["per_class"][cn] = {
            "tp": len(tp), "fn": len(fn), "fp": len(fp),
            "fn_by_source": dict(Counter(r["source"] for r in fn)), "fp_by_source": dict(Counter(r["source"] for r in fp)),
            "tp_by_source": dict(Counter(r["source"] for r in tp)),
            "fn_with_other_class_overlap": sum(1 for r in fn if r.get("overlapping_other")),
            "fp_overlapping_a_gt_iou_ge_0.1": sum(1 for r in fp if r["best_iou_any_gt"] >= 0.1),
            "fp_in_images_without_gt": sum(1 for r in fp if r["n_gt_in_image"] == 0),
            "fp_conf_median": round(statistics.median([r["conf"] for r in fp]), 3) if fp else None,
            "area_tp": stats(tp, "area"), "area_fn": stats(fn, "area"), "aspect_tp": stats(tp, "aspect"), "aspect_fn": stats(fn, "aspect"),
        }
    (a.out / "error_analysis.json").write_text(json.dumps(rep, indent=1), encoding="utf-8")
    print(json.dumps({k: rep[k] for k in ("n_val_boxes", "size_only_accuracy_on_val", "size_only_confusion")}))
    for cn, v in rep["per_class"].items():
        print(cn, {k: v[k] for k in ("tp", "fn", "fp", "fn_by_source", "fp_by_source", "fn_with_other_class_overlap", "fp_overlapping_a_gt_iou_ge_0.1", "fp_in_images_without_gt", "fp_conf_median", "area_tp", "area_fn")})


if __name__ == "__main__":
    main()
