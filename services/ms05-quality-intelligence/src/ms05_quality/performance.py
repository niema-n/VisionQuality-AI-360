"""Predictive performance measured against definitive human verdicts."""

import math

from .kpi import rate, wilson


def confusion(rows):
    tp = sum(row["verdict"] == "defect" and row["above_threshold"] for row in rows)
    fp = sum(row["verdict"] == "normal" and row["above_threshold"] for row in rows)
    fn = sum(row["verdict"] == "defect" and not row["above_threshold"] for row in rows)
    tn = sum(row["verdict"] == "normal" and not row["above_threshold"] for row in rows)
    return tp, fp, fn, tn


def metrics(rows):
    tp, fp, fn, tn = confusion(rows)
    total = len(rows)
    precision, recall = (tp / (tp + fp) if tp + fp else None), (tp / (tp + fn) if tp + fn else None)
    f1 = 2 * precision * recall / (precision + recall) if precision and recall else None
    return {"n": total, "tp": tp, "fp": fp, "fn": fn, "tn": tn, "accuracy": rate(tp + tn, total),
            "precision": precision, "recall": recall, "f1": f1,
            "false_positive_rate": fp / (fp + tn) if fp + tn else None,
            "false_negative_rate": fn / (fn + tp) if fn + tp else None}


def two_proportion_p(a_success, a_total, b_success, b_total):
    """Two-sided z-test for a difference between independent proportions."""
    pooled = (a_success + b_success) / (a_total + b_total)
    error = math.sqrt(pooled * (1 - pooled) * (1 / a_total + 1 / b_total))
    if error == 0:
        return 1.0
    z = (a_success / a_total - b_success / b_total) / error
    return math.erfc(abs(z) / math.sqrt(2))


def analyse(rows, product, *, window, minimum, floor, alpha=0.05, drop=0.10):
    """Compare the newest reviewed window with the reviewed window before it."""
    reviewed = sorted((row for row in rows if row["verdict"] in {"defect", "normal"}),
                      key=lambda row: (row["reviewed_at"] or "", row["id"]))
    current, reference = reviewed[-window:], reviewed[-2 * window:-window]
    base = {"reviewed_total": len(reviewed), "window": window, "minimum": minimum, "accuracy_floor": floor,
            "diagnostic_only": any(row.get("qualification") == "predictive_no_go"
                                   or row.get("decision") == "human_review_required" for row in rows),
            "models": sorted({row["model_version"] for row in current}),
            "sampling_note": "Reviewed cases are not a random sample when active learning chooses them."}
    if len(current) < minimum:
        return {**base, "status": "insufficient_data", "current": metrics(current) if current else None,
                "reference": None, "degraded": None, "reasons": []}
    now_metrics = metrics(current)
    old_metrics = metrics(reference) if len(reference) >= minimum else None
    correct = now_metrics["tp"] + now_metrics["tn"]
    interval = wilson(correct, now_metrics["n"])
    reasons = []
    if interval[1] < floor:
        reasons.append("accuracy_confidence_below_floor")
    if old_metrics is not None:
        old_correct = old_metrics["tp"] + old_metrics["tn"]
        p_value = two_proportion_p(correct, now_metrics["n"], old_correct, old_metrics["n"])
        if p_value < alpha and correct / now_metrics["n"] < old_correct / old_metrics["n"] - drop:
            reasons.append("accuracy_dropped_versus_reference")
    else:
        p_value = None
    return {**base, "status": "ok", "current": now_metrics, "reference": old_metrics, "p_value": p_value,
            "degraded": bool(reasons), "reasons": reasons,
            "interpretation": "Agreement between model decisions and human verdicts on reviewed cases."}


ABSTAINED = "human_review_required"


def summarise(groups):
    """Label coverage and performance from grouped counts ``(verdict, decision, above_threshold, n)``.

    Abstentions (the model asked for a human review) are never counted as predictions: the confusion matrix and the
    ratios use the decided cases only; abstained cases that a human then labelled are reported on their own. Pending
    cases carry no label. Nothing here changes a threshold or a decision."""
    total = reviewed = pending = unresolved = abstentions = 0
    cell = {"tp": 0, "fp": 0, "fn": 0, "tn": 0, "abstained_defect": 0, "abstained_normal": 0}
    for verdict, decision, above, n in groups:
        total += n
        abstained = decision == ABSTAINED
        abstentions += n if abstained else 0
        if verdict is None:
            pending += n
        elif verdict == "unresolved":
            unresolved += n
        elif verdict in {"defect", "normal"}:
            reviewed += n
            if abstained:
                cell["abstained_" + verdict] += n
            else:
                cell[("tp" if above else "fn") if verdict == "defect" else ("fp" if above else "tn")] += n
    tp, fp, fn, tn = (cell[k] for k in ("tp", "fp", "fn", "tn"))
    ratios = {"precision": tp / (tp + fp) if tp + fp else None, "recall": tp / (tp + fn) if tp + fn else None,
              "false_positive_rate": fp / (fp + tn) if fp + tn else None,
              "accuracy": (tp + tn) / (tp + fp + fn + tn) if tp + fp + fn + tn else None}
    p, r = ratios["precision"], ratios["recall"]
    ratios["f1"] = 2 * p * r / (p + r) if p and r else None
    return {"total": total, "reviewed": reviewed, "pending": pending, "unresolved": unresolved,
            "abstentions": abstentions, "label_coverage": reviewed / total if total else None,
            "confusion": cell, "decided": tp + fp + fn + tn,
            "ratios": ratios}
