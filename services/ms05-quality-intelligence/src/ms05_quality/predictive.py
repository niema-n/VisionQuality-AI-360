"""Experimental predictive-quality module (L15ter). It qualifies nothing, promotes nothing and raises no alert.

Two strictly separated sources of information:
* the SYNTHETIC experiment bundle (``origin = synthetic``): results of a pre-registered evaluation on simulated data,
  served read-only after an integrity check;
* the REFERENCE RULE B2 (share of model-flagged inspections over 24 h) computed on real MS01 facts, only when the
  data are eligible. Otherwise the module abstains and says why.
B2 is an unqualified business reference: its threshold was calibrated on synthetic validation data only.
"""

import hashlib
import json
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path

import pandas as pd

BUNDLE = Path(__file__).parent / "data" / "l15ter_bundle.json"
MEANING = ("Experimental reference signal: the share of inspections flagged by the anomaly model over 24 hours. "
           "It is not a defect prediction, never implies conformity, and triggers no automatic action.")


class BundleError(Exception):
    """The experiment bundle is missing or does not match its seal."""


def _canonical(content) -> bytes:
    return json.dumps(content, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


@lru_cache(maxsize=4)
def load_bundle(path: Path = BUNDLE) -> dict:
    try:
        sealed = json.loads(Path(path).read_text(encoding="utf-8"))
        content = sealed["content"]
    except (OSError, ValueError, KeyError) as exc:
        raise BundleError("bundle_unreadable") from exc
    if hashlib.sha256(_canonical(content)).hexdigest() != sealed.get("content_sha256"):
        raise BundleError("bundle_integrity_failed")
    if content.get("promotable") is not False or content.get("origin") != "synthetic":
        raise BundleError("bundle_not_synthetic_non_promotable")
    return {**content, "integrity": {"content_sha256": sealed["content_sha256"], "verified": True}}


def _time(value: str) -> datetime:
    stamp = datetime.fromisoformat(value)
    return stamp if stamp.tzinfo else stamp.replace(tzinfo=UTC)


def reference(rows, product, source, *, now=None, window_hours=24, minimum_inspections=20, minimum_history_days=14):
    """Compute rule B2 on real facts, or abstain. ``rows`` are MS01 facts of one (product, source) scope."""
    bundle = load_bundle()
    rule = bundle["reference_rule"]
    now = now or datetime.now(UTC)
    stamps = sorted(_time(row["created_at"]) for row in rows)
    window = [row for row in rows if now - timedelta(hours=window_hours) < _time(row["created_at"]) <= now]
    history_days = (stamps[-1] - stamps[0]).total_seconds() / 86_400 if stamps else 0.0
    reasons = []
    if product == "screw":
        reasons.append("screw_predictive_no_go")
    if source != "operational":
        reasons.append("not_production_source")
    if not rows:
        reasons.append("no_inspections")
    if len(window) < minimum_inspections:
        reasons.append("window_too_small")
    if history_days < minimum_history_days:
        reasons.append("history_too_short")
    result = {
        "origin": source, "product": product, "experimental": True, "qualified": False, "promotable": False,
        "rule": {"id": rule["id"], "feature": rule["feature"], "threshold": rule["threshold"],
                 "calibrated_on": rule["calibrated_on"]},
        "eligibility": {"window_inspections": len(window), "required_window_inspections": minimum_inspections,
                        "history_days": round(history_days, 2), "required_history_days": minimum_history_days,
                        "production_source": source == "operational", "product_allowed": product != "screw"},
        "meaning": MEANING, "automatic_action": "none", "evaluated_at": now.isoformat(),
    }
    if reasons:
        return {**result, "status": "abstained", "abstention_reasons": reasons, "signal": None, "flag_rate_24h": None}
    rate = sum(bool(row["above_threshold"]) for row in window) / len(window)
    return {**result, "status": "reference_computed", "abstention_reasons": [], "flag_rate_24h": rate,
            "signal": "above_rule_threshold" if rate >= rule["threshold"] else "below_rule_threshold"}


def hourly_features(rows) -> pd.DataFrame:
    """Hourly distribution features of the predictive inputs (flag rate, score margin, brightness)."""
    if not rows:
        return pd.DataFrame(columns=["hour", "n", "flag_rate", "score_ratio", "brightness"])
    frame = pd.DataFrame(rows)
    frame["hour"] = pd.to_datetime(frame["created_at"], utc=True).dt.floor("h")
    threshold = frame["image_threshold"].where(frame["image_threshold"] != 0, 1.0)
    frame["score_ratio"] = frame["raw_score"] / threshold
    frame["flag"] = frame["above_threshold"].astype(float)
    grouped = frame.groupby("hour").agg(n=("flag", "size"), flag_rate=("flag", "mean"),
                                        score_ratio=("score_ratio", "mean"), brightness=("brightness", "mean"))
    return grouped.reset_index()


def monitor(rows, *, minimum_hours=24, drift_share=0.5, threshold=0.05):
    """Evidently distribution check of the predictive inputs: older half of the hours versus the recent half."""
    from .drift import _evidently

    frame = hourly_features(rows)
    base = {"engine": "evidently", "minimum_hours": minimum_hours, "hours": len(frame),
            "interpretation": "Distribution shift of experimental predictive inputs only. It raises no alert and "
                              "does not measure prediction quality."}
    half = len(frame) // 2
    if half < minimum_hours:
        return {**base, "status": "insufficient_data", "columns": {}}
    older, recent = frame.iloc[:half], frame.iloc[half:]
    columns = ["flag_rate", "score_ratio", "brightness"]
    try:
        details = _evidently(older, recent, columns, drift_share, threshold)
    except Exception as exc:  # Evidently surfaces many numerical errors with distinct types
        return {**base, "status": "error", "error": type(exc).__name__, "columns": {}}
    count = sum(item["drifted"] for item in details.values())
    return {**base, "status": "ok", "reference_hours": len(older), "current_hours": len(recent), "columns": details,
            "drifted_columns": count, "share": count / len(details) if details else 0.0,
            "dataset_drift": bool(details) and count / len(details) >= drift_share}
