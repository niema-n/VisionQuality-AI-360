"""Train and calibrate a single candidate inside the offline benchmark container."""

import argparse
import hashlib
import math
import platform
import random
import re
import resource
import statistics
from collections import Counter
from importlib import metadata
from pathlib import Path
from time import perf_counter

import numpy as np
from common import read_json, sha256, write_json
from models import Baseline, DeepCandidate, rgb_pixels

FILE = re.compile(r"train/good/([A-Za-z0-9_-]+\.png)")


def read_image(root: Path, row: dict) -> bytes:
    name = FILE.fullmatch(row["relative_image_path"])
    if name is None or row["original_split"] != "train" or row["label"] != "normal":
        raise ValueError("Only normal images from the official train are accessible")
    candidate = root / name[1]
    if not candidate.is_file() or candidate.is_symlink():
        raise ValueError("Invalid or missing benchmark source")
    content = candidate.read_bytes()
    if hashlib.sha256(content).hexdigest() != row["image_sha256"]:
        raise ValueError("Benchmark source differs from Gold")
    return content


def image(raw, row, size):
    return rgb_pixels(raw, size, row["pixel_mode"], row["width"], row["height"])


def calibration(scores: list[float], quantile: float) -> dict:
    if not scores or not all(math.isfinite(value) for value in scores):
        raise ValueError("Calibration requires nonempty finite validation scores")
    threshold = float(np.quantile(scores, quantile, method="higher"))
    false_alerts = sum(value > threshold for value in scores)
    return {"threshold": threshold, "false_alerts": false_alerts, "fpr": false_alerts / len(scores)}


def environment() -> dict:
    cpu = next(line.split(":", 1)[1].strip() for line in Path("/proc/cpuinfo").read_text().splitlines()
               if line.startswith("model name"))
    names = ("anomalib", "torch", "torchvision", "timm", "lightning", "pandas", "numpy",
             "scikit-learn", "scikit-image", "pillow", "pyarrow", "joblib")
    return {"cpu": cpu, "accelerator": "cpu", "python": platform.python_version(), "system": platform.platform(),
            "packages": {name: metadata.version(name) for name in names}}


def train(name, config, cohort, output: Path, image_root: Path, weights: Path, smoke: bool) -> None:
    random.seed(config["seed"])
    np.random.seed(config["seed"])
    settings = config["models"][name]
    deep = name != "baseline"
    if deep:
        import torch

        torch.manual_seed(config["seed"])
        torch.set_num_threads(config["cpu_threads"])
        torch.set_num_interop_threads(1)
        torch.use_deterministic_algorithms(True)

    def candidate():
        return DeepCandidate(name, settings, Path("/tmp/l07-engine")) if deep else Baseline(settings)

    train_rows = cohort["cohorts"]["train"]
    valid_rows = cohort["cohorts"]["validation"]
    if smoke:
        train_rows, valid_rows = train_rows[:8], valid_rows[:4]
    size = config["size"]
    if not all(row["scientific_split"] == "train" for row in train_rows):
        raise ValueError("Only the scientific train cohort can fit the candidate")
    if not all(row["scientific_split"] == "validation" for row in valid_rows):
        raise ValueError("Only the scientific validation cohort can calibrate the candidate")
    started = perf_counter()
    training = [image(read_image(image_root, row), row, size) for row in train_rows]
    load_seconds = perf_counter() - started
    model = candidate()
    started = perf_counter()
    if deep:
        model.fit(training, weights, config["batch_size"])
    else:
        model.fit(training)
    fit_seconds = perf_counter() - started
    del training

    validation = [(read_image(image_root, row), row) for row in valid_rows]
    scores, timings, maps = [], [], []
    for index in range(config["warmup"]):
        raw, row = validation[index % len(validation)]
        model.score(image(raw, row, size))
    for raw, row in validation:
        started = perf_counter()
        pixels = image(raw, row, size)
        if deep:
            prediction = model.predict(pixels)
            scores.append(float(prediction.pred_score.reshape(-1)[0]))
        else:
            scores.append(model.score(pixels))
        timings.append(perf_counter() - started)
        if deep:
            maps.append(prediction.anomaly_map.numpy().reshape(size, size))
    calibrated = calibration(scores, config["normal_quantile"])
    pixel_metrics = {}
    if maps:
        pooled = np.stack(maps)
        if not np.isfinite(pooled).all():
            raise ValueError("Validation map contains nonfinite values")
        pixel_threshold = float(np.quantile(pooled, config["normal_pixel_quantile"], method="higher"))
        pixel_metrics = {"pixel_threshold": pixel_threshold,
                         "validation_pixel_fpr": float((pooled > pixel_threshold).mean())}
    filename = "model.pt" if deep else "model.joblib"
    path = output / filename
    model.save(path)
    del model
    restored = candidate()
    restored.load(path)
    reloaded = []
    map_deltas = []
    for index, (raw, row) in enumerate(validation):
        pixels = image(raw, row, size)
        if deep:
            prediction = restored.predict(pixels)
            reloaded.append(float(prediction.pred_score.reshape(-1)[0]))
            current = prediction.anomaly_map.numpy().reshape(size, size)
            np.testing.assert_allclose(current, maps[index], rtol=1e-5, atol=1e-6)
            map_deltas.append(float(np.max(np.abs(current - maps[index]))))
        else:
            reloaded.append(restored.score(pixels))
    np.testing.assert_allclose(reloaded, scores, rtol=1e-5, atol=1e-6)
    if map_deltas:
        pixel_metrics["reload_map_max_abs_error"] = max(map_deltas)

    write_json(output / "validation.json", [{"image_id": row["image_id"], "score": score,
                                             "alert": score > calibrated["threshold"],
                                             "demo_training_status": row["demo_training_status"]}
                                            for row, score in zip(valid_rows, scores, strict=True)])
    write_json(output / "cohort.json", {
        "release": cohort["release"], "manifest_sha256": cohort["manifest_sha256"],
        "identities": {name: [row["image_id"] for row in rows] for name, rows in
                       (("train", train_rows), ("validation", valid_rows))},
        "historical_status": {name: dict(Counter(row["demo_training_status"] for row in rows)) for name, rows in
                              (("train", train_rows), ("validation", valid_rows))},
    })
    write_json(output / "environment.json", environment())
    write_json(output / "configuration.json", {
        "candidate": name, "parameters": settings, "worker": config, "smoke": smoke,
        "backbone_sha256": sha256(weights) if deep else None,
    })
    artifacts = {artifact: {"sha256": sha256(output / artifact), "size": (output / artifact).stat().st_size}
                 for artifact in (filename, "validation.json", "cohort.json", "configuration.json", "environment.json")}
    write_json(output / "checksums.json", artifacts)
    write_json(output / "result.json", {
        "model": name, "release": cohort["release"], "smoke": smoke,
        "artifacts": [*artifacts, "checksums.json", "result.json"],
        "metrics": {**pixel_metrics, "train_count": len(train_rows), "validation_count": len(valid_rows),
                    "validation_fpr": calibrated["fpr"], "validation_false_alerts": calibrated["false_alerts"],
                    "threshold": calibrated["threshold"], "training_seconds": fit_seconds,
                    "load_train_seconds": load_seconds, "validation_inference_seconds": sum(timings),
                    "latency_p50_ms": statistics.median(timings) * 1000,
                    "latency_p95_ms": float(np.quantile(timings, 0.95)) * 1000,
                    "peak_rss_mib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024,
                    "model_bytes": path.stat().st_size,
                    "reload_max_abs_error": max(abs(a - b) for a, b in zip(scores, reloaded, strict=True))},
    })


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", choices=("baseline", "patchcore", "padim"))
    parser.add_argument("--smoke", action="store_true")
    args = parser.parse_args()
    train(args.model, read_json(Path("/code/config.json")), read_json(Path("/input/cohort.json")), Path("/output"),
          Path("/images"), Path("/weights/resnet18-f37072fd.pth"), args.smoke)
