"""Detection metrics for the fastener detector: tested here, embedded verbatim in the Colab notebook.

Pure Python. A record is one image:
  {"image": str, "group": str, "source": str, "gts": [(cls, x1, y1, x2, y2), ...],
   "preds": [(cls, conf, x1, y1, x2, y2), ...], "width": int, "height": int}
`group` is the physical-part / session group: confidence intervals resample groups, never single images, because
views of one part are not independent. Classes are integer ids 0..3 (Bolt, Nut, Screw, Washer).
"""

from __future__ import annotations

import random

CLASS_NAMES = ["Bolt", "Nut", "Screw", "Washer"]
IOU_GRID = [round(0.5 + 0.05 * i, 2) for i in range(10)]


def iou(a, b) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def match_image(gts, preds, threshold, conf=0.0, ignore_class=False):
    """Greedy matching by confidence. Returns (matches, false_positives, misses): matches are (pred, gt) pairs."""
    order = sorted((p for p in preds if p[1] >= conf), key=lambda p: -p[1])
    taken, matches, extra = set(), [], []
    for p in order:
        best, best_iou = None, threshold
        for index, g in enumerate(gts):
            if index in taken or (not ignore_class and g[0] != p[0]):
                continue
            value = iou(p[2:], g[1:])
            if value >= best_iou:
                best, best_iou = index, value
        if best is None:
            extra.append(p)
        else:
            taken.add(best)
            matches.append((p, gts[best]))
    return matches, extra, [g for i, g in enumerate(gts) if i not in taken]


def class_counts(records, conf, threshold=0.5, classes=range(4)):
    """Per class tp / fp / fn at one confidence threshold and one IoU threshold."""
    out = {c: {"tp": 0, "fp": 0, "fn": 0} for c in classes}
    for r in records:
        matches, extra, misses = match_image(r["gts"], r["preds"], threshold, conf)
        for p, _ in matches:
            out[p[0]]["tp"] += 1
        for p in extra:
            out[p[0]]["fp"] += 1
        for g in misses:
            out[g[0]]["fn"] += 1
    return out


def prf(counts):
    tp, fp, fn = counts["tp"], counts["fp"], counts["fn"]
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"precision": precision, "recall": recall, "f1": f1}


def average_precision(records, cls, threshold):
    """COCO-style 101-point interpolated AP for one class at one IoU; None if the class has no ground truth."""
    total = sum(1 for r in records for g in r["gts"] if g[0] == cls)
    if total == 0:
        return None
    flags = []
    for r in records:
        gts = [g for g in r["gts"] if g[0] == cls]
        preds = sorted((p for p in r["preds"] if p[0] == cls), key=lambda p: -p[1])
        matches, _, _ = match_image(gts, preds, threshold)
        matched = {id(p) for p, _ in matches}
        flags += [(p[1], id(p) in matched) for p in preds]
    flags.sort(key=lambda f: -f[0])
    tp = fp = 0
    points = []
    for _, hit in flags:
        tp += hit
        fp += not hit
        points.append((tp / total, tp / (tp + fp)))
    ap = 0.0
    for i in range(101):
        level = i / 100
        ap += max((p for r, p in points if r >= level), default=0.0)
    return ap / 101


def mean_ap(records, classes=range(4)):
    """AP50, AP50-95 per class and their means over classes that have ground truth."""
    per_class = {}
    for c in classes:
        grid = [average_precision(records, c, t) for t in IOU_GRID]
        per_class[c] = None if grid[0] is None else {"ap50": grid[0], "ap50_95": sum(grid) / len(grid)}
    valid = [v for v in per_class.values() if v]
    return {"per_class": per_class, "map50": sum(v["ap50"] for v in valid) / len(valid) if valid else None,
            "map50_95": sum(v["ap50_95"] for v in valid) / len(valid) if valid else None}  # fmt: skip


def confusion(records, conf, threshold=0.5, classes=4):
    """Rows are true classes and a final 'background' row (false alarms); columns are predicted classes plus 'missed'."""  # noqa: E501
    size = classes + 1
    matrix = [[0] * size for _ in range(size)]
    for r in records:
        matches, extra, misses = match_image(r["gts"], r["preds"], threshold, conf, ignore_class=True)
        for p, g in matches:
            matrix[g[0]][p[0]] += 1
        for p in extra:
            matrix[classes][p[0]] += 1
        for g in misses:
            matrix[g[0]][classes] += 1
    return matrix


def recall_by_size(records, conf, threshold=0.5, edges=(32, 96)):
    """Recall for small / medium / large objects (square root of the box area in pixels)."""
    buckets = {"small": [0, 0], "medium": [0, 0], "large": [0, 0]}
    for r in records:
        _, _, misses = match_image(r["gts"], r["preds"], threshold, conf)
        missed = {id(g) for g in misses}
        for g in r["gts"]:
            side = ((g[3] - g[1]) * (g[4] - g[2])) ** 0.5
            key = "small" if side < edges[0] else "medium" if side < edges[1] else "large"
            buckets[key][1] += 1
            buckets[key][0] += id(g) not in missed
    return {k: (v[0] / v[1] if v[1] else None, v[1]) for k, v in buckets.items()}


def bootstrap(records, statistic, n=1000, seed=42, level=0.95):
    """Percentile interval of `statistic(records)` resampling whole groups with replacement."""
    if not records:
        return None
    by_group = {}
    for r in records:
        by_group.setdefault(r["group"], []).append(r)
    keys = sorted(by_group)
    rng = random.Random(seed)
    values = []
    for _ in range(n):
        sample = [r for k in (rng.choice(keys) for _ in keys) for r in by_group[k]]
        value = statistic(sample)
        if value is not None:
            values.append(value)
    values.sort()
    if not values:
        return None
    lo, hi = values[int((1 - level) / 2 * (len(values) - 1))], values[int((1 + level) / 2 * (len(values) - 1))]
    return {"estimate": statistic(records), "low": lo, "high": hi, "groups": len(keys), "resamples": len(values)}


def report(records, conf, classes=range(4), n_boot=1000, seed=42):
    """Everything the evaluation cell prints, for one set of records at one frozen confidence threshold."""
    counts = class_counts(records, conf, classes=classes)
    result = {"conf": conf, "images": len(records), "groups": len({r["group"] for r in records}),
              "per_class": {CLASS_NAMES[c]: {**counts[c], **prf(counts[c])} for c in classes},
              "map": mean_ap(records, classes), "confusion": confusion(records, conf),
              "recall_by_size": recall_by_size(records, conf)}  # fmt: skip
    for name, fn in (
        ("map50", lambda rs: mean_ap(rs, classes)["map50"]),
        ("macro_recall", lambda rs: _macro(rs, conf, classes, "recall")),
        ("macro_precision", lambda rs: _macro(rs, conf, classes, "precision")),
    ):
        result[name + "_ci"] = bootstrap(records, fn, n_boot, seed)
    by_source = {}
    for r in records:
        by_source.setdefault(r.get("source", "all"), []).append(r)
    result["map50_by_source"] = {s: mean_ap(rs, classes)["map50"] for s, rs in by_source.items()}
    return result


def _macro(records, conf, classes, key):
    counts = class_counts(records, conf, classes=classes)
    values = [prf(counts[c])[key] for c in classes if counts[c]["tp"] + counts[c]["fn"] > 0]
    return sum(values) / len(values) if values else None
