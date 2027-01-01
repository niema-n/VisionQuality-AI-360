"""Industrial KPIs computed from inspection facts and human reviews."""

import math
from collections import Counter
from datetime import datetime
from statistics import median


def wilson(successes: int, total: int, z: float = 1.96):
    """Return a Wilson score interval, or None when nothing was observed."""
    if total == 0:
        return None
    p = successes / total
    denominator = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / denominator
    margin = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / denominator
    return [max(0.0, centre - margin), min(1.0, centre + margin)]


def rate(successes: int, total: int):
    return {"count": successes, "total": total, "value": successes / total if total else None,
            "ci95": wilson(successes, total)}


def percentile(values, share):
    if not values:
        return None
    ordered = sorted(values)
    position = share * (len(ordered) - 1)
    low, high = math.floor(position), math.ceil(position)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def hours(start: str, end: str):
    return (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds() / 3600


def compute(rows, product: str, now: str, window_hours: int):
    """Summarise one product and source. Screw is never given an autonomous yield."""
    reviewed = [row for row in rows if row["verdict"] in {"defect", "normal"}]
    pending = [row for row in rows if row["verdict"] is None]
    flagged = sum(row["above_threshold"] for row in rows)
    defects = [row for row in reviewed if row["verdict"] == "defect"]
    span = hours(rows[0]["created_at"], rows[-1]["created_at"]) if len(rows) > 1 else 0.0
    latency = [hours(row["created_at"], row["reviewed_at"]) for row in reviewed if row["reviewed_at"]]
    scores = [row["inference_ms"] for row in rows]
    diagnostic = any(row.get("qualification") == "predictive_no_go" or row["decision"] == "human_review_required"
                     for row in rows)
    return {
        "inspections": len(rows), "window_hours": window_hours,
        "throughput_per_hour": len(rows) / span if span > 0 else None,
        "model_flagged_rate": rate(flagged, len(rows)),
        "first_pass_yield": None if diagnostic else rate(len(rows) - flagged, len(rows)),
        "human_review_required_rate": rate(sum(row["decision"] == "human_review_required" for row in rows), len(rows)),
        "review_coverage": rate(len(reviewed), len(rows)),
        "human_defect_rate": rate(len(defects), len(reviewed)),
        "defects_per_million_reviewed": len(defects) / len(reviewed) * 1e6 if reviewed else None,
        "unresolved": sum(row["verdict"] == "unresolved" for row in rows),
        "pending_review": len(pending),
        "oldest_pending_hours": max((hours(row["created_at"], now) for row in pending), default=None),
        "median_review_latency_hours": median(latency) if latency else None,
        "inference_ms": {"p50": percentile(scores, .5), "p95": percentile(scores, .95)},
        "defect_pareto": [{"defect_type": name or "unspecified", "count": count}
                          for name, count in Counter(row["defect_type"] for row in defects).most_common(10)],
        "models": sorted({row["model_version"] for row in rows}),
        "notes": ["Human rates describe reviewed inspections only; active learning selects uncertain cases and can "
                  "bias this sample.",
                  *(["Predictive NO-GO: human review is mandatory."] if diagnostic else [])],
    }
