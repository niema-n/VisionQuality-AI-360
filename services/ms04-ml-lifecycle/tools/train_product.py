"""Train one new PatchCore candidate from a verified custom release."""

import argparse
import hashlib
import json
import re
from pathlib import Path
from time import perf_counter

import numpy as np
import torch
from models import DeepCandidate, rgb_pixels
from ms02_vision.imaging import decode_png
from ms02_vision.recognition import colour_descriptor
from ms02_vision.settings import Settings
from sklearn.metrics import average_precision_score, roc_auc_score

BACKBONE_SHA = "f37072fd47e89c5e827621c5baffa7500819f7896bbacec160b1a16c560e07ec"
IMAGE_PATH = re.compile(r"(train|validation|evaluation)/[a-z0-9][a-z0-9_-]{0,39}/[A-Za-z0-9_-]+\.png")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def load_json(path):
    return json.loads(path.read_bytes())


def save_json(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8")


def cohort(root, size, blocked):
    encoded = (root / "manifest.json").read_bytes()
    manifest = json.loads(encoded)
    digest = sha(encoded)
    if root.name != digest or not (root / ".dvc").is_dir():
        raise ValueError("Expected a content-addressed DVC release")
    pointer = (root / "data.dvc").read_text(encoding="utf-8")
    match = re.search(r"(?m)^- md5: ([a-f0-9]{32}\.dir)$", pointer)
    if not match or not re.search(r"(?m)^  path: data$", pointer):
        raise ValueError("Invalid DVC data pointer")
    groups = {"train": [], "validation": [], "evaluation": []}
    fingerprints = set()
    for row in manifest["images"]:
        if not IMAGE_PATH.fullmatch(row["path"]) or row["path"].split("/")[:2] != [row["split"], row["label"]]:
            raise ValueError("Invalid release path")
        file = root / "data" / row["path"]
        if file.is_symlink() or not file.resolve(strict=True).is_relative_to(root / "data"):
            raise ValueError("Release link or path escape")
        data = file.read_bytes()
        raw = decode_png(data, Settings())
        pixels = sha(f"{raw.width}x{raw.height}\0".encode() + raw.convert("RGB").tobytes())
        if (sha(data) != row["sha256"] or pixels != row["pixel_sha256"]
                or {row["sha256"], pixels} & blocked or pixels in fingerprints):
            raise ValueError("Release integrity, split isolation or test exclusion failed")
        fingerprints.add(pixels)
        if row["split"] != "evaluation" and row["label"] != "normal":
            raise ValueError("Training and calibration require normal images")
        groups[row["split"]].append((rgb_pixels(data, size, row["mode"], row["width"], row["height"]),
                                     row["label"], colour_descriptor(raw)))
    if any(len(group) < 4 for group in groups.values()):
        raise ValueError("Training, calibration and evaluation each require at least four independent images")
    if len({label == "normal" for _, label, _ in groups["evaluation"]}) != 2:
        raise ValueError("Evaluation requires normals and defects")
    return manifest, digest, match[1], groups


def evaluate(candidate, observations, threshold):
    labels, scores, timings = [], [], []
    for pixels, label, _ in observations:
        start = perf_counter()
        scores.append(candidate.score(pixels))
        timings.append((perf_counter() - start) * 1000)
        labels.append(label != "normal")
    labels, scores = np.asarray(labels), np.asarray(scores)
    result = {"auroc": float(roc_auc_score(labels, scores)), "ap": float(average_precision_score(labels, scores)),
              "p50_ms": float(np.percentile(timings, 50)), "p95_ms": float(np.percentile(timings, 95)),
              "n_normal": int((~labels).sum()), "n_defect": int(labels.sum())}
    if threshold is not None:
        decision = scores > threshold
        tp, fp = int((decision & labels).sum()), int((decision & ~labels).sum())
        result.update(recall=tp / labels.sum(), fpr=fp / (~labels).sum(),
                      precision=tp / (tp + fp) if tp + fp else None, f1=2 * tp / (labels.sum() + tp + fp))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--exclusions", type=Path, required=True)
    parser.add_argument("--backbone", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--zero-shot-freeze", type=Path)
    parser.add_argument("--zero-shot-weight", type=Path)
    args = parser.parse_args()
    config = load_json(args.config)
    size, batch_size, seed = config["size"], config["batch_size"], config["seed"]
    ratio = config["coreset_sampling_ratio"]
    if (size not in {128, 256} or type(batch_size) is not int or not 1 <= batch_size <= 16
            or type(seed) is not int or not 0 <= seed <= 2**32 - 1 or not .005 <= ratio <= .1):
        raise ValueError("Invalid training configuration")
    output = args.output.resolve(strict=True)
    if (output / "receipt.json").exists():
        raise ValueError("Existing receipt protects against repeated training")
    blocked = set(args.exclusions.read_text(encoding="ascii").splitlines())
    if not blocked or any(not re.fullmatch(r"[a-f0-9]{64}", value) for value in blocked):
        raise ValueError("L08 exclusions are required")
    manifest, digest, pointer, groups = cohort(args.release.resolve(strict=True), size, blocked)
    if manifest["product"] in {"bottle", "metal_nut", "screw"}:
        raise ValueError("Training is reserved for new products")
    if sha(args.backbone.read_bytes()) != BACKBONE_SHA:
        raise ValueError("Unexpected approved ResNet-18 weights")
    torch.manual_seed(seed)
    torch.use_deterministic_algorithms(True)
    torch.set_num_threads(4)
    torch.set_num_interop_threads(1)
    parameters = {"backbone": "resnet18", "layers": ["layer2", "layer3"], "neighbors": 1,
                  "coreset_sampling_ratio": ratio}
    candidate = DeepCandidate("patchcore", parameters, Path("/tmp/ms04-train"))
    started = perf_counter()
    candidate.fit([row[0] for row in groups["train"]], args.backbone, batch_size)
    fit_seconds = perf_counter() - started
    predictions = [candidate.predict(row[0]) for row in groups["validation"]]
    normal_scores = [float(item.pred_score.reshape(-1)[0]) for item in predictions]
    threshold = float(np.quantile(normal_scores, .95, method="higher"))
    pixel_threshold = float(np.quantile(np.concatenate([p.anomaly_map.numpy().ravel() for p in predictions]),
                                        .995, method="higher"))
    metrics = evaluate(candidate, groups["evaluation"], threshold)
    candidate.save(output / "model.pt")
    centre = np.mean([row[2] for row in groups["train"]], axis=0)
    distances = [np.linalg.norm(np.asarray(row[2]) - centre) for row in groups["validation"]]
    radius = min(.12, max(.035, 1.25 * max(distances)))
    result = {"product": manifest["product"], "origin": manifest["origin"], "license": manifest["license"],
              "dataset_version": digest, "dvc": pointer, "model_sha256": sha((output / "model.pt").read_bytes()),
              "training_config": config, "fit_seconds": fit_seconds,
              "serving": {"dataset_version": digest, "parameters": parameters, "size": size,
                          "threshold": threshold, "pixel_threshold": pixel_threshold},
              "metrics": metrics, "recognition": {"centroid": centre.tolist(), "radius": float(radius)},
              "counts": {key: len(value) for key, value in groups.items()}}
    if args.zero_shot_freeze and args.zero_shot_weight:
        frozen_data = args.zero_shot_freeze.read_bytes()
        if sha(frozen_data) != "61544055326a6d967bd94a12826062593adfe68102566a4b49e8651acde9d619":
            raise ValueError("Unexpected zero-shot reference freeze")
        frozen = json.loads(frozen_data)
        weight_sha = sha(args.zero_shot_weight.read_bytes())
        run, = (run for run in frozen["runs"] if run["request"]["model"] == "patchcore"
                and run["artifact_sha256"]["model.pt"]["sha256"] == weight_sha)
        source = DeepCandidate("patchcore", run["request"]["hyperparameters"], Path("/tmp/ms04-zero-shot"))
        source.load(args.zero_shot_weight)
        _, _, _, reference_groups = cohort(args.release.resolve(strict=True), frozen["configuration"]["size"], blocked)
        result["zero_shot"] = {"mode": "cross_product_no_target_calibration", "l07_run_id": run["run_id"],
                               **evaluate(source, reference_groups["evaluation"], run["threshold"])}
    save_json(output / "receipt.json", result)
    print(f"Completed one fit in {fit_seconds:.2f}s and independent custom evaluation")


if __name__ == "__main__":
    main()
