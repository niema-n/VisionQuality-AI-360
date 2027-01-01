"""Import the nine immutable L07/L08 evidence relationships and registry versions."""

import argparse
import hashlib
import json
import re
from pathlib import Path

from .registry import MAX_WEIGHT_BYTES, Registry
from .store import Governance

FROZEN_SHA256 = "61544055326a6d967bd94a12826062593adfe68102566a4b49e8651acde9d619"
LOCK_SHA256 = "4950ce3d199737119ac1aa17642d0a57e88e619d53c2b12f4111453b39f56a7d"
L07_GIT = "55cdbf84983e7a43b04cb33191a80d74dee07489"
KEYS = ("auroc", "ap", "recall", "precision", "f1", "fpr", "p95_ms")
OBJECTIVES = {"auroc_min": .90, "recall_min": .90, "fpr_max": .10, "p95_ms_max": 2000}


def checked_json(path, expected):
    content = path.read_bytes()
    if hashlib.sha256(content).hexdigest() != expected:
        raise ValueError(f"Unexpected evidence digest: {path.name}")
    return json.loads(content)


def metadata(tracking, frozen, locked, persistence, row):
    request = row["request"]
    product, algorithm, train = request["product"], request["model"], row["run_id"]
    evaluation, = (value for value in persistence if value["product"] == product and value["model"] == algorithm)
    evaluated = evaluation["run_id"]
    if not re.fullmatch(r"[a-f0-9]{32}", train) or not re.fullmatch(r"[a-f0-9]{32}", evaluated):
        raise ValueError("Invalid evidence run identifier")
    train_run = tracking.get(train)
    eval_run = tracking.get(evaluated)
    train_tags = {tag["key"]: tag["value"] for tag in train_run["data"]["tags"]}
    eval_tags = {tag["key"]: tag["value"] for tag in eval_run["data"]["tags"]}
    if (train_run["info"]["status"] != "FINISHED" or eval_run["info"]["status"] != "FINISHED"
            or train_run["info"]["experiment_id"] == eval_run["info"]["experiment_id"]
            or train_tags.get("qualified_git_commit") != L07_GIT or eval_tags.get("l07_run_id") != train
            or eval_tags.get("scientific_lock_sha256") != LOCK_SHA256):
        raise ValueError("Training and evaluation lineage differs")
    stored_lock = tracking.artifact(eval_run["info"], "scientific-lock.json", 2**20)
    if hashlib.sha256(stored_lock).hexdigest() != LOCK_SHA256:
        raise ValueError("Remote L08 lock differs")
    receipt, = (value for value in locked["runs"] if value["frozen_run"]["run_id"] == train)
    if receipt["frozen_run"] != row:
        raise ValueError("Locked weights or thresholds differ")
    artifact = "model.joblib" if algorithm == "baseline" else "model.pt"
    weight_sha = row["artifact_sha256"][artifact]["sha256"]
    weights = tracking.artifact(train_run["info"], artifact, MAX_WEIGHT_BYTES)
    if hashlib.sha256(weights).hexdigest() != weight_sha:
        raise ValueError("Weights differ from the freeze")
    metrics = tracking.artifact(eval_run["info"], "metrics.json", 2**20)
    if hashlib.sha256(metrics).hexdigest() != evaluation["artifacts"]["metrics.json"]:
        raise ValueError("Evaluation metrics differ from the persistence receipt")
    ranks = json.loads(metrics)["ranks"]
    candidate = algorithm == "patchcore" and product in {"bottle", "metal_nut"}
    qualification = "diagnostic_only" if product == "screw" else "retrospective_evidence"
    limitations = "Independent confirmation and industrial criteria absent"
    if product == "screw":
        limitations += "; human review required and experimental deployment blocked"
    if product == "bottle" and algorithm == "patchcore":
        limitations += "; primary FPR exceeds 0.10"
    return {"name": f"vq360-{product}-{algorithm}", "product": product, "algorithm": algorithm,
            "l07_run_id": train, "l08_run_id": evaluated, "gold_version": row["release"]["versions"]["gold"],
            "gold_dvc": row["release"]["pointers"]["gold"], "source_dvc": row["release"]["pointers"]["source"],
            "model_sha256": weight_sha, "artifact_uri": train_run["info"]["artifact_uri"], "artifact_name": artifact,
            "image": request["image"], "configuration": receipt["configuration"],
            "preprocessing": frozen["preprocessing"], "threshold_rule": frozen["threshold_rule"],
            "threshold": row["threshold"], "pixel_threshold": row["pixel_threshold"],
            "pixel_threshold_provenance": ("L07: 99.5th percentile of normal Gold validation pixels"
                                           if row["pixel_threshold"] is not None else None),
            "official_summary": {key: ranks["official"][key] for key in KEYS},
            "metrics": ranks, "objectives": OBJECTIVES, "scientific_qualification": qualification,
            "scientific_lock_sha256": LOCK_SHA256, "limitations": limitations, "candidate": candidate,
            "compatibility": "anomalib-pytorch-cpu" if algorithm != "baseline" else "scikit-learn-joblib-offline"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mlflow", required=True)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--l07", type=Path, required=True)
    parser.add_argument("--l08", type=Path, required=True)
    parser.add_argument("--qualification", action="store_true")
    options = parser.parse_args()
    frozen = checked_json(options.l07 / "frozen-l08.json", FROZEN_SHA256)
    locked = checked_json(options.l08 / "scientific-lock.json", LOCK_SHA256)
    persistence = json.loads((options.l08 / "persistence.json").read_bytes())
    if len(frozen["runs"]) != 9 or len({row["run_id"] for row in frozen["runs"]}) != 9:
        raise ValueError("Unexpected frozen model roster")
    if len(persistence) != 9 or len({row["run_id"] for row in persistence}) != 9:
        raise ValueError("Unexpected evaluation roster")
    registry = Registry(options.mlflow)
    store = Governance(options.database, qualification=options.qualification)
    for row in frozen["runs"]:
        record = metadata(registry, frozen, locked, persistence, row)
        value = store.ingest(record, registry.register)
        print(f"{record['name']} version {value} {record['l07_run_id']} → {record['l08_run_id']}", flush=True)


if __name__ == "__main__":
    main()
