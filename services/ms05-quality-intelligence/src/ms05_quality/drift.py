"""Statistical data drift with Evidently. Drift never implies predictive degradation."""

import warnings

import pandas as pd

FAMILIES = {
    "visual": ["brightness", "contrast", "red", "green", "blue"],
    "score": ["raw_score", "score_ratio"],
    "decision": ["decision_anomaly"],
}


def frame(rows):
    data = pd.DataFrame(rows)
    data["score_ratio"] = data["raw_score"] / data["image_threshold"].where(data["image_threshold"] != 0, 1.0)
    data["decision_anomaly"] = data["above_threshold"].astype(int).map({1: "anomaly", 0: "normal"})
    return data


def _evidently(reference, current, columns, drift_share, threshold):
    from evidently import DataDefinition, Dataset, Report
    from evidently.presets import DataDriftPreset

    numerical = [name for name in columns if name != "decision_anomaly"]
    categorical = [name for name in columns if name == "decision_anomaly"]
    definition = DataDefinition(numerical_columns=numerical, categorical_columns=categorical)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        preset = DataDriftPreset(columns=columns, drift_share=drift_share, num_method="ks", cat_method="z",
                                 threshold=threshold)
        snapshot = Report([preset], include_tests=False).run(
            Dataset.from_pandas(current[columns], data_definition=definition),
            Dataset.from_pandas(reference[columns], data_definition=definition),
        ).dict()
    drifted = {}
    for metric in snapshot["metrics"]:
        config = metric["config"]
        if config["type"].endswith("ValueDrift"):
            p_value = float(metric["value"])
            drifted[config["column"]] = {"test": config["method"], "p_value": p_value,
                                         "threshold": config["threshold"], "drifted": p_value < config["threshold"]}
    return drifted


def analyse(reference_rows, current_rows, *, minimum, drift_share, threshold):
    """Compare one reference and one current window across visual, score and decision families."""
    base = {"reference_n": len(reference_rows), "current_n": len(current_rows), "minimum": minimum,
            "engine": "evidently", "drift_share_threshold": drift_share, "p_value_threshold": threshold}
    if len(reference_rows) < minimum or len(current_rows) < minimum:
        return {**base, "status": "insufficient_data", "families": {}, "model_changed": None}
    reference, current = frame(reference_rows), frame(current_rows)
    changed = {row["model_version"] for row in reference_rows} != {row["model_version"] for row in current_rows}
    families = {}
    for name, columns in FAMILIES.items():
        try:
            details = _evidently(reference, current, columns, drift_share, threshold)
        except Exception as exc:  # Evidently surfaces many numerical errors with distinct types
            families[name] = {"status": "error", "error": type(exc).__name__, "columns": {}}
            continue
        count = sum(item["drifted"] for item in details.values())
        share = count / len(details) if details else 0.0
        families[name] = {"status": "ok", "columns": details, "drifted_columns": count, "share": share,
                          "dataset_drift": share >= drift_share}
    ok = [item for item in families.values() if item["status"] == "ok"]
    return {**base, "status": "ok" if ok else "error", "families": families, "model_changed": changed,
            "interpretation": "Statistical distribution shift only. It does not measure prediction quality."}
