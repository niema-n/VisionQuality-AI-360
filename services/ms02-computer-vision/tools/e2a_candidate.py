# ruff: noqa: E501
"""L15C.3C T1+T2 - integrity, reproducibility and traceability of the E2a Screw candidate, then its MLflow record (host, `.venv-train`).

Nothing is trained or scored here: every check recomputes from stored artefacts. The MLflow run is tagged non-promotable; the Model Registry is not used.

  .venv-train/Scripts/python.exe services/ms02-computer-vision/tools/e2a_candidate.py [--no-mlflow]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(Path(__file__).parent))
import screw_experiments as se  # noqa: E402

EV = REPO / "evidence/l15c3b"
sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()  # noqa: E731


def load(p: Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-mlflow", action="store_true")
    a = ap.parse_args()
    lock, res = load(EV / "selection_lock.json"), load(EV / "E2a/result.json")
    conf, ledger, e5 = load(EV / "E2a/confirm_result.json"), load(EV / "ledger.json"), load(EV / "E5/result.json")
    split = load(REPO / "experiments/l15c3/screw_dev_confirm_split.json")
    gold = next((REPO / "evidence/ms03-l06/gold/mvtec_ad-screw").iterdir())
    test = pd.read_parquet(gold / "test-official.parquet")
    cols = ["image_id", "label", "defect_type", "defect_area_ratio"]
    dev, cf = test[test.image_id.isin(set(split["dev"]))].sort_values("image_id"), test[test.image_id.isin(set(split["confirm"]))].sort_values("image_id")
    checks: dict[str, object] = {}
    checks["model_sha256_matches_lock_and_result"] = sha(EV / "E2a/model.pt") == lock["model_sha256"] == res["model_sha256"] == conf["model_sha256"]
    checks["plan_sha256_is_preregistered"] = sha(REPO / "experiments/l15c3/screw_remediation.json") == lock["plan_sha256"]
    checks["split_sha256_is_preregistered"] = sha(REPO / "experiments/l15c3/screw_dev_confirm_split.json") == ledger["split_sha256"]
    checks["selection_sha256_matches_lock"] = sha(EV / "selection.json") == lock["selection_sha256"]
    checks["resnet18_weights_sha256"] = res["weights_sha256"] == sha(REPO / "evidence/ms04-l07/weights/resnet18-f37072fd.pth")
    th = se.thresholds(list(res["validation_scores"].values()), [res["dev_scores"][i] for i in dev[dev.label == "normal"].image_id])
    checks["thresholds_recomputed_from_validation_normals"] = all(abs(th[k] - lock[k if k != "val_q95" else "threshold"]) < 1e-12 for k in ("val_q95", "val_q99", "norm_q90"))
    m_dev = se.metrics_for(res["dev_scores"], dev[cols], th)
    checks["dev_metrics_recomputed"] = abs(m_dev["auroc"] - res["dev_metrics"]["auroc"]) < 1e-12 and m_dev["policies"]["val_q95"]["tp"] == res["dev_metrics"]["policies"]["val_q95"]["tp"]
    frozen = {"val_q95": lock["threshold"], "val_q99": lock["val_q99"], "norm_q90": lock["norm_q90"]}
    m_conf = se.metrics_for(conf["confirm_scores"], cf[cols], frozen)
    checks["confirm_metrics_recomputed_with_locked_thresholds"] = abs(m_conf["auroc"] - 0.9991379310344828) < 1e-12 and m_conf["policies"]["val_q95"]["tp"] == 50 and m_conf["policies"]["val_q95"]["fp"] == 0
    checks["confirm_looked_at_once"] = sum(1 for e in ledger["events"] if "confirm" in e.get("event", "")) <= 1 and ledger["confirm"].get("auroc") is not None and conf["confirm_ids_read"] == len(split["confirm"])
    checks["lock_written_before_confirm_result"] = lock["locked_at"] < datetime.fromtimestamp((EV / "E2a/confirm_result.json").stat().st_mtime, UTC).isoformat(timespec="seconds")
    checks["reproducibility_independent_refit_E5_identical_params"] = {"model_sha256_equal": load(EV / "E5/params.json")["composed_from"] == ["E2a"] and sha(EV / "E5/model.pt") == sha(EV / "E2a/model.pt"),
                                                                     "dev_scores_identical": e5["dev_scores"] == res["dev_scores"], "validation_scores_identical": e5["validation_scores"] == res["validation_scores"]}
    ms02 = REPO / "evidence/l15c3c/ms02/e2a_ms02_check.json"
    checks["ms02_isolated_parity"] = load(ms02)["summary"] if ms02.exists() else "not yet run"
    ok = all(v is True or (isinstance(v, dict) and all(x is True for x in v.values())) for k, v in checks.items() if k != "ms02_isolated_parity")
    record = {"candidate": "E2a", "created": datetime.now(UTC).isoformat(timespec="seconds"), "status": "experimental_non_promotable", "promotable": False, "qualification": "predictive_no_go (Screw), scientific NO-GO",
              "parameters": res["parameters"], "model_sha256": lock["model_sha256"], "model_bytes": (EV / "E2a/model.pt").stat().st_size, "threshold_frozen": lock["threshold"],
              "dev": {"auroc": res["dev_metrics"]["auroc"], "val_q95": res["dev_metrics"]["policies"]["val_q95"]}, "confirm_single_look": {"auroc": m_conf["auroc"], "val_q95": m_conf["policies"]["val_q95"]},
              "latency_ms_experiment": res["latency_ms"], "peak_rss_mib": res["peak_rss_mib"], "ledger_mlflow_run_ids": {k: v.get("mlflow_run_id") for k, v in ledger["experiments"].items()} | {"confirm": ledger["confirm"].get("mlflow_run_id")},
              "limits": ["160 images already scored by the frozen L08 model: DEV/CONFIRM is a post-hoc split, not an independent cohort", "single MVTec AD source, laboratory conditions (CC BY-NC-SA 4.0), no physical screws",
                         "58 anomalous confirm images: Wilson interval about +-9 points", "thread_side (0.73) and manipulated_front (0.67) recall remain weak", "p95 latency about 3x the frozen model", "CONFIRM must never be reused to adjust E2a"],
              "checks": checks, "all_integrity_checks_pass": ok}
    out = REPO / "docs/refactoring/l15c3c"
    out.mkdir(parents=True, exist_ok=True)
    (out / "e2a_candidate.json").write_text(json.dumps(record, indent=1), encoding="utf-8")
    print(json.dumps({"all_integrity_checks_pass": ok, **{k: v for k, v in checks.items() if k != "ms02_isolated_parity"}}, indent=1))
    if a.no_mlflow or not ok:
        return 0 if ok else 1
    import mlflow  # noqa: PLC0415

    mlflow.set_tracking_uri("sqlite:///" + (REPO / "runs/l15c2/mlflow/mlflow.db").resolve().as_posix())
    mlflow.set_experiment("l15c3c-e2a-candidate")
    with mlflow.start_run(run_name="E2a-experimental-candidate") as run:
        mlflow.set_tags({"candidate": "E2a", "status": "experimental_non_promotable", "promotable": "false", "promotion": "none", "qualification": "false", "scientific_verdict": "NO-GO", "product": "screw",
                         "routing_policy": "abstain (predictive_no_go)", "limits": " | ".join(record["limits"])[:5000], "model_registry": "not_registered", "confirm_policy": "single look spent; never reuse to adjust"})
        mlflow.log_params({**{k: str(v) for k, v in res["parameters"].items()}, "model_sha256": lock["model_sha256"], "threshold_frozen": lock["threshold"], "plan_sha256": lock["plan_sha256"], "seed": res["seed"]})
        for pre, m in (("dev", record["dev"]), ("confirm", record["confirm_single_look"])):
            mlflow.log_metrics({f"{pre}/auroc": m["auroc"], f"{pre}/recall": m["val_q95"]["recall"], f"{pre}/fpr": m["val_q95"]["fpr"] or 0.0, f"{pre}/tp": m["val_q95"]["tp"], f"{pre}/fn": m["val_q95"]["fn"], f"{pre}/fp": m["val_q95"]["fp"]})
        mlflow.log_metrics({"latency_p50_ms": res["latency_ms"]["p50"], "latency_p95_ms": res["latency_ms"]["p95"], "peak_rss_mib": res["peak_rss_mib"], "model_bytes": record["model_bytes"]})
        for f in (out / "e2a_candidate.json", EV / "selection_lock.json", EV / "selection.json", EV / "E2a/result.json", EV / "E2a/confirm_result.json", REPO / "docs/l15c3b-screw-remediation.md"):
            mlflow.log_artifact(str(f), "e2a")
        if ms02.exists():
            mlflow.log_artifact(str(ms02), "e2a")
        record["mlflow_run_id"] = run.info.run_id
    (out / "e2a_candidate.json").write_text(json.dumps(record, indent=1), encoding="utf-8")
    print("mlflow_run_id", record["mlflow_run_id"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
