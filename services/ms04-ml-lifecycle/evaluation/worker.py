"""Run frozen inference and replay image and localization metrics in Docker."""

import argparse
import hashlib
import io
import re
import resource
from pathlib import Path
from time import perf_counter

import numpy as np
import pandas as pd
from common import read_json, sha256, write_json
from metrics import PixelMetrics, image_metrics
from models import Baseline, DeepCandidate, rgb_pixels
from PIL import Image

HASH = re.compile(r"[a-f0-9]{64}")
TEST_IMAGE = re.compile(r"test/([a-z0-9_]+)/([A-Za-z0-9_-]+)\.png")
COLUMNS = [
    "dataset_id", "dataset_version", "gold_version", "scientific_split", "original_split",
    "image_id", "duplicate_group", "relative_image_path", "image_sha256", "pixel_mode", "width", "height",
    "relative_mask_path", "mask_sha256", "label", "defect_type", "primary_exclusion",
    "previously_seen_demo", "used_in_demo_training", "demo_training_status",
]


def cohort(bundle, release, expected):
    files = ("test-official.parquet", "test-primary.parquet", "leakage.json")
    index = bundle / "checksums.json"
    if sha256(index) != release["sha256"]["gold_checksums"]:
        raise ValueError("Gold evaluation index differs from the frozen release")
    checksums = read_json(index)
    if any(sha256(bundle / name) != checksums[name] for name in files):
        raise ValueError("Gold test or exclusion hash differs")
    official = pd.read_parquet(bundle / files[0], columns=COLUMNS).sort_values("image_id").reset_index(drop=True)
    primary = pd.read_parquet(bundle / files[1], columns=COLUMNS).sort_values("image_id").reset_index(drop=True)
    if len(official) != expected["official"] or len(primary) != expected["primary"]:
        raise ValueError("Gold test sizes differ from the protocol")
    excluded = {row["image_id"]: row["primary_exclusion"]
                for row in read_json(bundle / files[2])["primary_exclusions"]}
    if excluded != dict(official.loc[official.primary_exclusion.ne(""), ["image_id", "primary_exclusion"]].values):
        raise ValueError("Gold exclusions do not match")
    pd.testing.assert_frame_equal(primary, official.loc[~official.image_id.isin(excluded)].reset_index(drop=True))
    identities = {"dataset_id": release["dataset_id"], "dataset_version": release["versions"]["silver"],
                  "gold_version": release["versions"]["gold"], "scientific_split": "test", "original_split": "test"}
    if (any(official[field].isna().any() or not official[field].eq(value).all() for field, value in identities.items())
            or not official.image_id.is_unique or not official.relative_image_path.is_unique
            or official.label.value_counts().to_dict()
            != {"normal": expected["normal"], "anomalous": expected["anomalous"]}):
        raise ValueError("Gold test identity, counts or role differ")
    rows = official.astype(object).where(official.notna(), None).to_dict("records")
    for row in rows:
        match = TEST_IMAGE.fullmatch(row["relative_image_path"])
        anomalous = row["label"] == "anomalous"
        if (not match or match[1] != row["defect_type"] or (match[1] != "good") != anomalous
                or not HASH.fullmatch(row["image_sha256"]) or not row["duplicate_group"]
                or row["pixel_mode"] not in {"L", "RGB"} or min(row["width"], row["height"]) <= 0):
            raise ValueError("Invalid evaluation source metadata")
        mask = f"ground_truth/{match[1]}/{match[2]}_mask.png"
        if ((anomalous and (row["relative_mask_path"] != mask or not HASH.fullmatch(row["mask_sha256"] or "")))
                or (not anomalous and (row["relative_mask_path"] is not None or row["mask_sha256"] is not None))):
            raise ValueError("Invalid evaluation mask metadata")
        row["anomalous"] = anomalous
        row["primary"] = row["image_id"] not in excluded
    return rows


def verified_bytes(root, relative, digest):
    location = root / relative
    if not location.is_relative_to(root) or location.resolve(strict=True) != location:
        raise ValueError("Evaluation path must be a canonical source path")
    encoded = location.read_bytes()
    if hashlib.sha256(encoded).hexdigest() != digest:
        raise ValueError("Evaluation source hash differs")
    return encoded


def verified_mask(root, row):
    shape = (row["height"], row["width"])
    relative = row["relative_mask_path"]
    if relative is None:
        return np.zeros(shape, dtype=bool)
    with Image.open(io.BytesIO(verified_bytes(root, relative, row["mask_sha256"]))) as mask:
        pixels = np.asarray(mask)
        if (mask.format != "PNG" or pixels.shape != shape
                or not set(np.unique(pixels).tolist()) <= {0, 1, 255} or (pixels.max() == 255 and (pixels == 1).any())):
            raise ValueError("Gold mask is not native and binary")
        return pixels != 0


def predict(job, plan, rows, source, model_path, output):
    run = job["frozen_run"]
    name = run["request"]["model"]
    settings = job["configuration"]
    is_spatial = name != "baseline"
    size = settings["worker"]["size"]
    if sha256(model_path) != job["model_sha256"]:
        raise ValueError("Model differs from the L07 SHA-256")
    if is_spatial:
        import torch

        torch.manual_seed(plan["seed"])
        torch.set_num_threads(settings["worker"]["cpu_threads"])
        torch.set_num_interop_threads(1)
        torch.use_deterministic_algorithms(True)
        candidate = DeepCandidate(name, settings["parameters"], Path("/tmp/l08"))
    else:
        candidate = Baseline(settings["parameters"])
    candidate.load(model_path)
    neutral = io.BytesIO()
    Image.new("RGB", (size, size)).save(neutral, format="PNG")
    for _ in range(plan["warmup"]):
        candidate.score(rgb_pixels(neutral.getvalue(), size, "RGB", size, size))

    maps_path = output / "maps.npy"
    maps = np.lib.format.open_memmap(maps_path, mode="w+", dtype=np.float32,
                                   shape=(len(rows), size, size)) if is_spatial else None
    for index, row in enumerate(rows):
        encoded = verified_bytes(source, row["relative_image_path"], row["image_sha256"])
        started = perf_counter()
        pixels = rgb_pixels(encoded, size, row["pixel_mode"], row["width"], row["height"])
        if is_spatial:
            prediction = candidate.predict(pixels)
            score = float(prediction.pred_score.reshape(-1)[0])
            current = prediction.anomaly_map.numpy().reshape(size, size)
        else:
            score = candidate.score(pixels)
        row["latency_ms"] = 1000 * (perf_counter() - started)
        if maps is not None:
            maps[index] = current
        if not np.isfinite(score):
            raise ValueError("Model emitted a nonfinite score")
        row["score"] = score
        row["alert"] = score > run["threshold"]
    if maps is not None:
        maps.flush()
    if sha256(model_path) != job["model_sha256"]:
        raise ValueError("Model changed during evaluation")
    write_json(output / "predictions.json", rows)
    write_json(output / "inference.json", {"images": len(rows), "peak_rss_mib": resource.getrusage(
        resource.RUSAGE_SELF).ru_maxrss / 1024, "source_model_sha256": job["model_sha256"]})
    names = ["predictions.json", "inference.json", *(["maps.npy"] if is_spatial else [])]
    write_json(output / "prediction-checksums.json", {name: sha256(output / name) for name in names})


def projected_map(item, width, height):
    return np.array(Image.fromarray(item).resize((width, height), Image.Resampling.BILINEAR))


def evaluate(job, plan, source, output, mode):
    index = read_json(output / "prediction-checksums.json")
    if any(sha256(output / name) != value for name, value in index.items()):
        raise ValueError("Saved predictions differ from their fingerprints")
    rows = read_json(output / "predictions.json")
    run = job["frozen_run"]
    maps = np.load(output / "maps.npy", mmap_mode="r", allow_pickle=False) if "maps.npy" in index else None
    cohorts = {"official": rows, "primary": [row for row in rows if row["primary"]]}
    result, curves = {}, {}
    for name, subset in cohorts.items():
        result[name], curves[name] = image_metrics(subset, run["threshold"], plan["replicates"], plan["seed"])
        result[name]["pixel"] = None
    if maps is not None:
        official = PixelMetrics(plan["pixel_bins"], plan["aupro_limit"], run["pixel_threshold"])
        primary = PixelMetrics(plan["pixel_bins"], plan["aupro_limit"], run["pixel_threshold"])
        for row, item in zip(rows, maps, strict=True):
            mask = verified_mask(source, row)
            scores = projected_map(item, row["width"], row["height"])
            official.update(scores, mask)
            if row["primary"]:
                primary.update(scores, mask)
        result["official"]["pixel"], result["primary"]["pixel"] = official.result(), primary.result()
    payload = {"ranks": result, "curves": curves, "inference": read_json(output / "inference.json")}
    if mode == "replay":
        if payload != read_json(output / "metrics.json"):
            raise ValueError("Prediction replay did not reproduce the original metrics")
        write_json(output / "replay.json", {"metrics_sha256": sha256(output / "metrics.json"), "matched": True})
    else:
        write_json(output / "metrics.json", payload)
        examples(rows, maps, source, output)
        plot_curves(curves, result, output)


def plot_curves(curves, results, output):
    from matplotlib import pyplot as plt

    figure, axes = plt.subplots(2, 3, figsize=(11, 6), layout="constrained")
    for index, name in enumerate(("official", "primary")):
        roc, pr, confusion = axes[index]
        data = curves[name]
        if data is not None:
            roc.plot(data["fpr"], data["recall"])
            roc.plot([0, 1], [0, 1], linestyle=":", color="grey")
            pr.step(data["recall"], data["precision"], where="pre")
        roc.set(xlim=(0, 1), ylim=(0, 1.02), xlabel="FPR", ylabel="Recall", title=f"{name} ROC")
        pr.set(xlim=(0, 1), ylim=(0, 1.02), xlabel="Recall", ylabel="Precision", title=f"{name} PR")
        cells = results[name]["confusion"]
        matrix = [[cells["tn"], cells["fp"]], [cells["fn"], cells["tp"]]]
        confusion.imshow(matrix, cmap="Blues", alpha=.45)
        for row in range(2):
            for column in range(2):
                confusion.text(column, row, matrix[row][column], ha="center", va="center")
        confusion.set(xticks=[0, 1], yticks=[0, 1], xticklabels=["Normal", "Anomaly"],
                      yticklabels=["Normal", "Anomaly"], xlabel="Predicted", ylabel="Observed", title=name)
    figure.savefig(output / "curves.png", dpi=120)
    plt.close(figure)


def examples(rows, maps, source, output):
    chosen = set()
    for index, row in enumerate(rows):
        key = {
            (True, True): "tp", (False, True): "fp", (True, False): "fn", (False, False): "tn",
        }[row["anomalous"], row["alert"]]
        if key in chosen:
            continue
        chosen.add(key)
        raw = verified_bytes(source, row["relative_image_path"], row["image_sha256"])
        size = 256
        rgb = rgb_pixels(raw, size, row["pixel_mode"], row["width"], row["height"])
        mask = Image.fromarray(verified_mask(source, row)).resize((size, size), Image.Resampling.NEAREST)
        panel = Image.new("RGB", (size * (3 if maps is not None else 2), size))
        panel.paste(Image.fromarray(rgb), (0, 0))
        panel.paste(mask.convert("RGB"), (size, 0))
        if maps is not None:
            item = maps[index]
            scaled = (item - item.min()) / max(float(np.ptp(item)), 1e-12)
            heat = np.stack((scaled, scaled * .38, np.zeros_like(scaled)), axis=-1)
            overlay = np.uint8(np.clip(.55 * rgb + 255 * .45 * heat, 0, 255))
            panel.paste(Image.fromarray(overlay), (2 * size, 0))
        panel.save(output / f"example-{key}.png")
    write_json(output / "examples.json", {
        key: next(row["image_id"] for row in rows if (row["anomalous"], row["alert"]) == state)
        for key, state in (("tp", (True, True)), ("fp", (False, True)), ("fn", (True, False)), ("tn", (False, False)))
        if key in chosen
    })


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("predict", "metrics", "replay"))
    args = parser.parse_args()
    job, plan = read_json(Path("/job.json")), read_json(Path("/eval/plan.json"))
    output, source = Path("/output"), Path("/data")
    if args.mode == "predict":
        product = job["frozen_run"]["request"]["product"]
        rows = cohort(Path("/gold"), job["frozen_run"]["release"], plan["products"][product])
        predict(job, plan, rows, source, Path("/model"), output)
    else:
        evaluate(job, plan, source, output, args.mode)
