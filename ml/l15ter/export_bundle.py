# ruff: noqa: E501
"""Export the L15ter synthetic evaluation to a compact, hash-sealed bundle served read-only by MS05.

Host tool (run with the training venv). It reads the committed evidence under docs/refactoring/l15ter/cd and the two
MLflow runs, and it never reads the test split or retrains anything. The bundle is data, not a model.
"""

import hashlib
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "docs" / "refactoring" / "l15ter" / "cd"
OUT = ROOT / "services" / "ms05-quality-intelligence" / "src" / "ms05_quality" / "data" / "l15ter_bundle.json"
MODELS = ("B0", "B1", "B2", "B3", "RF", "XGB", "LGBM")
ARTIFACTS = ("pr_curve.png", "calibration.png", "shap_top.png", "result_test.json", "selection_lock.json",
             "design_checks.json", "grid_results.json", "env_licences.json")


def canonical(content) -> bytes:
    return json.dumps(content, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def thin(values, points=60):
    step = max(1, len(values) // points)
    return [round(v, 4) for v in values[::step]]


def mlflow_runs(ids):
    """Run metadata read from the local MLflow store (read-only); None if MLflow is unavailable."""
    try:
        import mlflow  # noqa: PLC0415

        os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")
        mlflow.set_tracking_uri("sqlite:///" + str(ROOT / "runs" / "l15c2" / "mlflow" / "mlflow.db"))
        runs = {}
        for name, run_id in ids.items():
            run = mlflow.get_run(run_id)
            runs[name] = {"run_id": run_id, "run_name": run.info.run_name, "status": run.info.status,
                          "metrics": len(run.data.metrics), "params": len(run.data.params),
                          "tags": {k: run.data.tags.get(k) for k in ("promotable", "origin", "scientific_verdict")}}
        return runs
    except Exception as exc:  # the export must stay reproducible without MLflow
        return {"unavailable": type(exc).__name__}


def central():
    """Receipt of the publication to the MS04 MLflow tracking server (tracking only, no Model Registry entry)."""
    path = EVIDENCE / "mlflow_ms04.json"
    if not path.exists():
        return None
    receipt = json.loads(path.read_text(encoding="utf-8"))
    return {"tracking": receipt["tracking"], "experiment": receipt["experiment"], "experiment_id": receipt["experiment_id"],
            "key_tag": "l15ter_key", "keys": {k: v["key"] for k, v in receipt["runs"].items()},
            "model_registry": receipt["model_registry"],
            "runs": {k: {"run_id": v["run_id"], "run_name": "fit-and-selection" if k == "fit" else "single-test-evaluation",
                         "status": v["status"], "metrics": v["metrics"], "params": v["params"],
                         "tags": {"promotable": v["promotable"], "origin": "synthetic", "scientific_verdict": "NO-GO"}}
                     for k, v in receipt["runs"].items()}}


def build():
    result = json.loads((EVIDENCE / "result_test.json").read_text(encoding="utf-8"))
    lock = json.loads((EVIDENCE / "selection_lock.json").read_text(encoding="utf-8"))
    design = json.loads((EVIDENCE / "design_checks.json").read_text(encoding="utf-8"))
    runs = json.loads((EVIDENCE / "mlflow_runs.json").read_text(encoding="utf-8"))
    main = result["datasets"]["synthetic-campaign-A"]
    candidate = result["candidate"]
    rule_threshold = lock["thresholds"]["B2"]
    datasets = {}
    for name, item in result["datasets"].items():
        datasets[name] = {
            "rows": item["rows"], "positives": item["positives"], "prevalence": item["prevalence"],
            "models": {m: {k: v for k, v in item["models"][m].items() if k in
                           ("pr_auc", "pr_auc_ci95", "recall", "precision", "f1", "mcc", "brier", "ece10",
                            "alerts", "false_alerts", "threshold")} for m in MODELS},
            "candidate_minus_best_baseline": item["candidate_minus_best_baseline"],
            "prevalence_gap_candidate": item["prevalence_gap_candidate"],
            "refit_on_own_train": item.get("refit_on_own_train"),
        }
    content = {
        "bundle": "l15ter-synthetic-v1", "origin": "synthetic", "promotable": False,
        "scientific_verdict": "NO-GO", "exploratory_verdict": "NO-GO",
        "protocol_sha256": result["protocol_sha256"], "locked_at": lock["locked_at"],
        "target": {"name": "degradation_next_24h", "tau": 0.12, "horizon_hours": 24,
                   "note": "Observable target from human-confirmed defects; the latent truth exists only in simulation."},
        "candidate": candidate, "best_baseline": result["best_baseline"],
        "reference_rule": {"id": "B2", "feature": "flag_rate_24h", "threshold": rule_threshold,
                           "calibrated_on": "synthetic validation split only",
                           "status": "unqualified_business_reference",
                           "meaning": "Share of inspections flagged by the anomaly model over 24 h; a signal to look at, not a prediction of defects."},
        "datasets": datasets,
        "decision": result["decision"],
        "calibration_candidate": main["calibration"],
        "pr_curve_candidate": {"precision": thin(main["pr_curve"]["precision"]), "recall": thin(main["pr_curve"]["recall"])},
        "shap_mean_abs": dict(sorted(main["shap"]["mean_abs"].items(), key=lambda kv: -kv[1])[:15]),
        "shap_by_group": main["shap"]["by_group"],
        "false_alerts_candidate": main["false_alerts"],
        "slices": main["slices"], "ablation": main["ablation"],
        "rolling_origin": main["rolling_origin"], "latency_ms_per_1000_rows": main["latency"],
        "design_checks": {"pass": design["pass"], "embargo_ok": design["embargo_ok"],
                          "target_uses_flags_or_scores": design["target_uses_flags_or_scores"]},
        "non_promotion_reasons": [
            {"code": "no_gain_over_baseline", "text": "The best model does not beat the best baseline by 0.05 PR-AUC (difference interval includes 0)."},
            {"code": "brier_not_better", "text": "Brier score is not better than the best baseline."},
            {"code": "selection_overfit", "text": "Validation PR-AUC (0.653) does not carry over to the test split (0.425): selection overfit."},
            {"code": "synthetic_only", "text": "All data are synthetic; the real corpus has about 222 laboratory inspections and 1 human verdict."},
            {"code": "unstable", "text": "Results are unstable across rolling origins and on the 12-positive stress scenario."},
            {"code": "scientific_no_go", "text": "Scientific qualification is NO-GO and promotable is false by construction."}],
        "mlflow": {"experiment": runs["experiment"], "tracking": "local store (host), not the MS04 registry",
                   "registered_models": 0, "runs": mlflow_runs(runs["runs"]), "central": central()},
        "artifacts": {name: {"sha256": sha256(EVIDENCE / name), "bytes": (EVIDENCE / name).stat().st_size}
                      for name in ARTIFACTS},
    }
    return {"content": content, "content_sha256": hashlib.sha256(canonical(content)).hexdigest()}


if __name__ == "__main__":
    bundle = build()
    OUT.write_text(json.dumps(bundle, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({"out": str(OUT), "bytes": OUT.stat().st_size, "content_sha256": bundle["content_sha256"]}))
    sys.exit(0)
