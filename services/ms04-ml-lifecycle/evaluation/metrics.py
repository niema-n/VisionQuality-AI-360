"""Deterministic image metrics and bounded-memory native-grid localization metrics."""

from collections import defaultdict
from math import sqrt

import numpy as np


def ratio(numerator, denominator):
    return numerator / denominator if denominator else None


def wilson(successes, total):
    if not total:
        return None
    z = 1.959963984540054
    p = successes / total
    scale = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / scale
    radius = z * sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / scale
    return [max(0, centre - radius), min(1, centre + radius)]


def rank(positive, negative):
    """Counts at score levels in descending order. Keep ties at one threshold."""
    positives, negatives = positive.sum(axis=-1), negative.sum(axis=-1)
    total = np.cumsum(positive + negative, axis=-1)
    cum = np.cumsum(positive, axis=-1)
    tpr = cum / np.maximum(positives[..., None], 1)
    fpr = np.cumsum(negative, axis=-1) / np.maximum(negatives[..., None], 1)
    precision = cum / np.maximum(total, 1)
    tpr = np.concatenate((np.zeros_like(tpr[..., :1]), tpr), axis=-1)
    fpr = np.concatenate((np.zeros_like(fpr[..., :1]), fpr), axis=-1)
    ap = (np.diff(tpr, axis=-1) * precision).sum(axis=-1)
    auc = np.trapezoid(tpr, fpr, axis=-1)
    valid = (positives > 0) & (negatives > 0)
    return auc, ap, valid, tpr, fpr, precision


def bootstrap_weights(labels, groups, replicates, seed):
    members = defaultdict(list)
    for index, group in enumerate(groups):
        members[group].append(index)
    strata = defaultdict(list)
    group_names = list(members)
    for index, group in enumerate(group_names):
        classes = tuple(sorted({bool(labels[i]) for i in members[group]}))
        strata[classes].append(index)
    rng = np.random.default_rng(seed)
    frequencies = np.zeros((replicates, len(group_names)), dtype=np.int32)
    for stratum in strata.values():
        picked = rng.choice(stratum, size=(replicates, len(stratum)), replace=True)
        np.add.at(frequencies, (np.arange(replicates)[:, None], picked), 1)
    group_indices = {group: index for index, group in enumerate(group_names)}
    return frequencies[:, [group_indices[group] for group in groups]]


def image_metrics(rows, threshold, replicates, seed):
    labels = np.array([row["anomalous"] for row in rows], dtype=bool)
    scores = np.array([row["score"] for row in rows], dtype=np.float64)
    if not len(rows) or not np.isfinite(scores).all():
        raise ValueError("Expected nonempty finite image scores")
    pred = scores > threshold
    tp, tn = int((pred & labels).sum()), int((~pred & ~labels).sum())
    fp, fn = int((pred & ~labels).sum()), int((~pred & labels).sum())
    rates = {"precision": (tp, tp + fp), "recall": (tp, tp + fn), "specificity": (tn, tn + fp),
             "fpr": (fp, fp + tn), "fnr": (fn, fn + tp)}
    values = {name: ratio(*pair) for name, pair in rates.items()}
    recall, specificity = values["recall"], values["specificity"]
    values["balanced_accuracy"] = ((recall + specificity) / 2
                                   if recall is not None and specificity is not None else None)
    values["f1"] = ratio(2 * tp, 2 * tp + fp + fn)
    intervals = {name: wilson(*pair) for name, pair in rates.items()}
    order = np.argsort(-scores, kind="stable")
    ordered_scores, ordered_labels = scores[order], labels[order]
    boundaries = np.r_[0, np.flatnonzero(np.diff(ordered_scores)) + 1]
    positive = np.add.reduceat(ordered_labels.astype(int), boundaries)
    negative = np.add.reduceat((~ordered_labels).astype(int), boundaries)
    auc, ap, valid, tpr, fpr, precision = rank(positive, negative)
    values.update({"auroc": float(auc) if valid else None, "ap": float(ap) if valid else None})
    curves = None
    bootstrap_valid = 0
    intervals.update({"auroc": None, "ap": None})
    if valid:
        groups = [rows[index]["duplicate_group"] for index in order]
        weights = bootstrap_weights(ordered_labels, groups, replicates, seed)
        pos = np.add.reduceat(weights * ordered_labels, boundaries, axis=-1)
        neg = np.add.reduceat(weights * ~ordered_labels, boundaries, axis=-1)
        aucs, aps, accepted, *_ = rank(pos, neg)
        bootstrap_valid = int(accepted.sum())
        if bootstrap_valid:
            intervals["auroc"] = np.quantile(aucs[accepted], [0.025, 0.975]).tolist()
            intervals["ap"] = np.quantile(aps[accepted], [0.025, 0.975]).tolist()
        curves = {"thresholds": [None, *ordered_scores[boundaries].tolist()], "fpr": fpr.tolist(),
                  "recall": tpr.tolist(), "precision": [1.0, *precision.tolist()]}
    timings = [row["latency_ms"] for row in rows]
    return {**values, "confusion": {"tp": tp, "tn": tn, "fp": fp, "fn": fn}, "ci95": intervals,
            "bootstrap_valid": bootstrap_valid, "p50_ms": float(np.median(timings)),
            "p95_ms": float(np.quantile(timings, 0.95))}, curves


class PixelMetrics:
    """Pool score bins and component-weighted foreground mass one image at a time."""

    def __init__(self, bins, limit, threshold):
        self.positive = np.zeros(bins, dtype=np.int64)
        self.negative = np.zeros(bins, dtype=np.int64)
        self.component_mass = np.zeros(bins)
        self.components = 0
        self.dice = []
        self.iou = []
        self.limit, self.threshold = limit, threshold

    def update(self, scores, mask):
        from scipy.ndimage import label

        if scores.shape != mask.shape or not np.isfinite(scores).all() or (scores < 0).any():
            raise ValueError("Expected aligned, finite nonnegative pixel scores")
        bins = len(self.positive)
        values = scores.astype(np.float64)
        indices = np.minimum((bins * (values / (1 + values))).astype(np.int32), bins - 1)
        foreground = indices[mask]
        self.positive += np.bincount(foreground, minlength=bins)
        self.negative += np.bincount(indices[~mask], minlength=bins)
        if not foreground.size:
            return
        components, count = label(mask, structure=np.ones((3, 3), dtype=bool))
        labels = components[mask]
        weights = 1 / np.bincount(labels)[labels]
        self.component_mass += np.bincount(foreground, weights=weights, minlength=bins)
        self.components += count
        if self.threshold is not None:
            predicted = scores > self.threshold
            overlap = int((predicted & mask).sum())
            self.dice.append(ratio(2 * overlap, int(predicted.sum()) + foreground.size))
            self.iou.append(ratio(overlap, int((predicted | mask).sum())))

    def result(self):
        auc, ap, valid, _, fpr, _ = rank(self.positive[::-1], self.negative[::-1])
        aupro = None
        if self.components and self.negative.sum():
            pro = np.r_[0.0, self.component_mass[::-1].cumsum() / self.components]
            stop = np.searchsorted(fpr, self.limit, side="right")
            y = np.interp(self.limit, fpr, pro)
            aupro = float(np.trapezoid(np.r_[pro[:stop], y], np.r_[fpr[:stop], self.limit]) / self.limit)
        positives, negatives = int(self.positive.sum()), int(self.negative.sum())
        ties = int(self.positive @ self.negative)
        return {"pixel_auroc": float(auc) if valid else None, "pixel_ap": float(ap) if valid else None,
                "aupro": aupro, "dice": float(np.mean(self.dice)) if self.dice else None,
                "iou": float(np.mean(self.iou)) if self.iou else None, "overlap_images": len(self.dice),
                "components": self.components, "positive_pixels": positives, "negative_pixels": negatives,
                "pixel_auroc_tie_bound": ratio(ties, 2 * positives * negatives)}
