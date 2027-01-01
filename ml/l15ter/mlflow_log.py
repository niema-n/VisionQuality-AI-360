# ruff: noqa: E501
"""L15ter.D T7 - record the fit and the single test evaluation in the local MLflow (host, `.venv-train`). Everything is tagged synthetic and promotable=false;
no model is registered. Reads the result files written by the training image."""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import mlflow

REPO = Path(__file__).resolve().parents[2]
RUN = Path(sys.argv[1]) if len(sys.argv) > 1 else REPO / "evidence/l15ter/run"


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def main() -> int:
    lock = json.loads((RUN / "selection_lock.json").read_text(encoding="utf-8"))
    test = json.loads((RUN / "result_test.json").read_text(encoding="utf-8"))
    grid = json.loads((RUN / "grid_results.json").read_text(encoding="utf-8"))
    bench = json.loads((RUN / "bench.json").read_text(encoding="utf-8"))
    design = json.loads((RUN / "design_checks.json").read_text(encoding="utf-8"))
    env = {"image": "vq360-ml:l15ter", "requirements_lock_sha256": sha(REPO / "ml/l15ter/env/requirements.lock"), "dockerfile_sha256": sha(REPO / "ml/l15ter/env/Dockerfile")}
    mlflow.set_tracking_uri("sqlite:///" + (REPO / "runs/l15c2/mlflow/mlflow.db").resolve().as_posix())
    mlflow.set_experiment("l15ter-predictive-quality")
    base_tags = {"stage": "exploratory", "origin": "synthetic", "promotable": "false", "promotion": "none", "qualification": "false", "scientific_verdict": "NO-GO", "protocol_sha256": lock["protocol_sha256"], "model_registry": "not_registered", **{f"env_{k}": v for k, v in env.items()}}
    ids = {}
    with mlflow.start_run(run_name="fit-and-selection") as run:
        mlflow.set_tags({**base_tags, "kind": "fit", "candidate": lock["candidate"], "best_baseline": lock["best_baseline"]})
        mlflow.log_params({"seed": 42, "candidate": lock["candidate"], **{f"candidate_{k}": v for k, v in lock["candidate_params"].items()}, "train_rows": lock["train_rows"], "validation_rows": lock["validation_rows"], "test_rows_read_during_fit": lock["test_rows_read"]})
        for i, v in lock["validation"].items():
            mlflow.log_metrics({f"val/{i}/{k}": float(x) for k, x in v.items() if isinstance(x, int | float)})
        mlflow.log_metrics({"fit_cpu_seconds": lock["cpu_seconds"], "fit_wall_seconds": lock["wall_seconds"], "fit_peak_rss_mib": lock["peak_rss_mib"], "grid_configs": len(grid), "bench_projected_s": bench["projected_total_s_upper"]})
        for name in ("selection_lock.json", "grid_results.json", "bench.json", "design_checks.json", "env_licences.json"):
            mlflow.log_artifact(str(RUN / name), "fit")
        mlflow.log_artifact(str(REPO / "ml/l15ter/protocol.json"), "fit")
        mlflow.log_artifact(str(REPO / "ml/l15ter/env/requirements.lock"), "fit")
        ids["fit"] = run.info.run_id
    with mlflow.start_run(run_name="single-test-evaluation") as run:
        mlflow.set_tags({**base_tags, "kind": "test", "candidate": test["candidate"], "best_baseline": test["best_baseline"], "design_checks_pass": str(design["pass"]), "exploratory_go": str(test["decision"]["exploratory_go"]), "lock_run": ids["fit"]})
        for ds, res in test["datasets"].items():
            short = ds.removeprefix("synthetic-")
            mlflow.log_metrics({f"{short}/rows": res["rows"], f"{short}/positives": res["positives"], f"{short}/prevalence": res["prevalence"]})
            for i, m in res["models"].items():
                mlflow.log_metrics({f"{short}/{i}/{k}": float(v) for k, v in m.items() if isinstance(v, int | float)})
                mlflow.log_metrics({f"{short}/{i}/pr_auc_ci_lo": m["pr_auc_ci95"][0], f"{short}/{i}/pr_auc_ci_hi": m["pr_auc_ci95"][1]})
            mlflow.log_metrics({f"{short}/delta_pr_auc": res["candidate_minus_best_baseline"]["pr_auc"], f"{short}/delta_ci_lo": res["candidate_minus_best_baseline"]["ci95"][0], f"{short}/delta_ci_hi": res["candidate_minus_best_baseline"]["ci95"][1]})
        main = test["datasets"]["synthetic-campaign-A"]
        mlflow.log_metrics({**{f"latency/{i}/{k}": v for i, d in main["latency"].items() for k, v in d.items()}, **{f"false_alerts/{k}": float(v) for k, v in main["false_alerts"].items()},
                            **{f"shap_group/{g}": v for g, v in main["shap"]["by_group"].items()}, "cpu_seconds": test["resources"]["cpu_seconds"], "wall_seconds": test["resources"]["wall_seconds"], "peak_rss_mib": test["resources"]["peak_rss_mib"]})
        for label, a in main["ablation"].items():
            mlflow.log_metrics({f"ablation/{label}/val_pr_auc": a["val_pr_auc"], f"ablation/{label}/test_pr_auc": a["test_pr_auc"]})
        mlflow.log_params({k: str(v) for k, v in test["decision"].items() if k != "rule"})
        for name in ("result_test.json", "test_opened.json", "pr_curve.png", "calibration.png", "shap_top.png"):
            mlflow.log_artifact(str(RUN / name), "test")
        ids["test"] = run.info.run_id
    (RUN / "mlflow_runs.json").write_text(json.dumps({"experiment": "l15ter-predictive-quality", "runs": ids, "promotable": False}), encoding="utf-8")
    print(json.dumps(ids))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
