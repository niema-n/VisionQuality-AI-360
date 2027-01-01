"""Enroll verified custom training and evaluation receipts without repeating a fit."""

import argparse
import hashlib
import json
from pathlib import Path

from .products import PRODUCT_CODE
from .registry import MAX_WEIGHT_BYTES, Registry
from .store import Governance


def run_for(tracker, experiment, key, purpose, files, metrics):
    result = tracker.call("runs/search", {"experiment_ids": [experiment],
                                         "filter": f"tags.validation_key = '{key}-{purpose}'", "max_results": 2})
    matches = result.get("runs", [])
    if len(matches) > 1:
        raise ValueError("Ambiguous training or evaluation history")
    run = matches[0]["info"] if matches else tracker.create(experiment, purpose, {"validation_key": f"{key}-{purpose}"})
    if run["status"] != "FINISHED":
        for path in files:
            tracker.upload(run, path)
        tracker.log(run["run_id"], {}, {name: value for name, value in metrics.items() if value is not None})
        tracker.status(run["run_id"], "FINISHED")
    return run


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mlflow", required=True)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--qualification", action="store_true")
    args = parser.parse_args()
    receipt = args.output / "receipt.json"
    raw = receipt.read_bytes()
    result = json.loads(raw)
    product = result["product"]
    if not PRODUCT_CODE.fullmatch(product):
        raise ValueError("Invalid enrolled product")
    db = Governance(args.database, qualification=args.qualification)
    declared = [row for row in db.products() if row["code"] == product]
    if not declared or declared[0]["mode"] != "experimental" or product in {"bottle", "metal_nut", "screw"}:
        raise ValueError("Use a new registered experimental product")
    weight = args.output / "model.pt"
    if (weight.stat().st_size > MAX_WEIGHT_BYTES
            or hashlib.sha256(weight.read_bytes()).hexdigest() != result["model_sha256"]):
        raise ValueError("Custom artifact verification failed")
    tracker = Registry(args.mlflow)
    experiment = tracker.experiment("vq360-custom-experimental")
    key = hashlib.sha256(raw).hexdigest()
    train = run_for(tracker, experiment, key, f"{product}-training", (receipt, weight),
                    {"fit_seconds": result["fit_seconds"]})
    evaluated = run_for(tracker, experiment, key, f"{product}-evaluation", (receipt,), result["metrics"])
    remote = tracker.artifact(train, weight.name, MAX_WEIGHT_BYTES)
    if hashlib.sha256(remote).hexdigest() != result["model_sha256"]:
        raise ValueError("MLflow weight differs from the local receipt")
    if tracker.artifact(evaluated, receipt.name, 128 * 1024) != raw:
        raise ValueError("MLflow evaluation differs from the local receipt")
    serving, metrics = result["serving"], result["metrics"]
    synthetic = result["origin"] == "synthetic"
    pass_gate = (metrics["auroc"] >= .90 and metrics["recall"] >= .90 and metrics["fpr"] <= .10
                 and metrics["p95_ms"] <= 2000)
    model = {"name": f"vq360-{product}-patchcore", "product": product, "algorithm": "patchcore",
             "artifact_uri": train["artifact_uri"], "artifact_name": weight.name,
             "model_sha256": result["model_sha256"],
             "l07_run_id": train["run_id"], "l08_run_id": evaluated["run_id"],
             "training_run_id": train["run_id"], "evaluation_run_id": evaluated["run_id"],
             "gold_version": result["dataset_version"], "gold_dvc": result["dvc"],
             "configuration": result["training_config"],
             "preprocessing": "resnet18_rgb_imagenet", "threshold": serving["threshold"],
             "pixel_threshold": serving["pixel_threshold"], "compatibility": "anomalib-pytorch-cpu",
             "official_summary": metrics, "scientific_qualification": "experimental_evaluation",
             "limitations": "Synthetic qualification fixture" if synthetic else "Experimental gate only",
             "candidate": pass_gate and not synthetic, "qualification_fixture": synthetic,
             "serving": serving, "recognition": result["recognition"],
             "dataset_origin": result["origin"], "dataset_license": result["license"],
             "metrics": {"evaluation": metrics}}
    version = db.ingest(model, tracker.register)
    print(f"{model['name']} v{version} training run {train['run_id']} evaluation run {evaluated['run_id']}")


if __name__ == "__main__":
    main()
