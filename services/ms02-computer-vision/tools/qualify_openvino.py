"""Compare frozen PatchCore with the Anomalib OpenVINO export on Gold validation."""

import argparse
import hashlib
import resource
from pathlib import Path
from time import perf_counter

import numpy as np

from benchmark.common import read_json, sha256, write_json
from benchmark.models import DeepCandidate, image_tensor, rgb_pixels
from prepare_models import FROZEN_SHA256

# Freeze the numerical tolerances before running the comparison.
ATOL = 1e-4
RTOL = 1e-4
THREADS = 4


def prepare(product, weight_dir, cohort_path, raw, output):
    freeze = weight_dir / "frozen-l08.json"
    if sha256(freeze) != FROZEN_SHA256:
        raise ValueError("Unexpected freeze")
    manifest = read_json(freeze)
    run, = (row for row in manifest["runs"] if row["request"]["product"] == product
            and row["request"]["model"] == "patchcore")
    if sha256(cohort_path) != run["request"]["cohort_sha256"]:
        raise ValueError("Unexpected qualification cohort")
    rows = read_json(cohort_path)["cohorts"]["validation"]
    if len(rows) != manifest["configuration"]["products"][product]["validation"]:
        raise ValueError("Unexpected qualification cohort size")
    samples = []
    size = manifest["configuration"]["size"]
    for row in rows:
        relative = Path(row["relative_image_path"])
        if (relative.parent.as_posix() != "train/good" or row["scientific_split"] != "validation"
                or row["label"] != "normal" or row["gold_version"] != run["release"]["versions"]["gold"]):
            raise ValueError("Expected validation-normal samples")
        encoded = (raw / relative.name).read_bytes()
        if hashlib.sha256(encoded).hexdigest() != row["image_sha256"]:
            raise ValueError("Unexpected input digest")
        pixels = rgb_pixels(encoded, size, row["pixel_mode"], row["width"], row["height"])
        samples.append(image_tensor(pixels).numpy())
    np.save(output / "validation-inputs.npy", np.stack(samples))
    write_json(output / "receipt.json", {"run_id": run["run_id"], "threshold": run["threshold"],
                                        "gold": run["release"]["versions"]["gold"], "atol": ATOL, "rtol": RTOL,
                                        "inputs_sha256": sha256(output / "validation-inputs.npy"),
                                        "weights_sha256": run["artifact_sha256"]["model.pt"]["sha256"],
                                        "sample_ids": [row["image_id"] for row in rows],
                                        "hyperparameters": run["request"]["hyperparameters"]})


def candidate(product, weight_dir, output, receipt):
    import torch

    torch.set_num_threads(THREADS)
    torch.set_num_interop_threads(1)
    torch.use_deterministic_algorithms(True)
    path = weight_dir / f"{product}.pt"
    if sha256(path) != receipt["weights_sha256"]:
        raise ValueError("Unexpected weights")
    model = DeepCandidate("patchcore", receipt["hyperparameters"], output)
    model.load(path)
    return model.module


def benchmark(predict, data, output, backend, model_bytes):
    neutral = np.zeros_like(data[0:1])
    for _ in range(5):
        predict(neutral)
    scores, maps, timings = [], [], []
    for sample in data:
        started = perf_counter()
        score, spatial = predict(sample[None])
        timings.append((perf_counter() - started) * 1000)
        scores.append(score)
        maps.append(np.array(spatial, copy=True))
    np.savez(output / f"{backend}.npz", scores=np.array(scores), maps=np.stack(maps))
    write_json(output / f"{backend}.json", {"n": len(data), "p50_ms": float(np.median(timings)),
                                            "p95_ms": float(np.quantile(timings, .95)),
                                            "rss_mib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024,
                                            "model_bytes": model_bytes})


def compare(output, receipt):
    with np.load(output / "torch.npz") as torch, np.load(output / "openvino.npz") as ov:
        scores, maps = torch["scores"], torch["maps"]
        others, overlays = ov["scores"], ov["maps"]
        if scores.shape != others.shape or maps.shape != overlays.shape:
            raise ValueError("Export output shapes differ")
        threshold = receipt["threshold"]
        value = {"max_score_error": float(np.max(np.abs(scores - others))),
                 "max_map_error": float(np.max(np.abs(maps - overlays))),
                 "decisions_different": int(np.count_nonzero((scores > threshold) != (others > threshold))),
                 "scores_within_tolerance": bool(np.allclose(scores, others, atol=ATOL, rtol=RTOL)),
                 "maps_within_tolerance": bool(np.allclose(maps, overlays, atol=ATOL, rtol=RTOL)),
                 "torch": read_json(output / "torch.json"), "openvino": read_json(output / "openvino.json")}
    write_json(output / "comparison.json", value)
    return int(not (value["scores_within_tolerance"] and value["maps_within_tolerance"]
                    and value["decisions_different"] == 0))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("prepare", "export", "torch", "openvino", "compare"))
    parser.add_argument("product", choices=("bottle", "metal_nut"))
    args = parser.parse_args()
    output, weight_dir = Path("/output"), Path("/models")
    if args.stage == "prepare":
        prepare(args.product, weight_dir, Path("/cohort.json"), Path("/validation"), output)
        return 0
    receipt = read_json(output / "receipt.json")
    if sha256(output / "validation-inputs.npy") != receipt["inputs_sha256"]:
        raise ValueError("Unexpected validation inputs")
    data = np.load(output / "validation-inputs.npy", mmap_mode="r")
    if args.stage == "export":
        model = candidate(args.product, weight_dir, output, receipt)
        model.to_openvino(output, input_size=(256, 256), onnx_kwargs={"opset_version": 18, "dynamic_axes": {}})
    elif args.stage == "torch":
        import torch

        model = candidate(args.product, weight_dir, output, receipt)

        def predict_torch(batch):
            with torch.inference_mode():
                channels_last = np.ascontiguousarray(np.moveaxis(batch, 1, -1)).transpose(0, 3, 1, 2)
                result = model.model(torch.from_numpy(channels_last))
                return float(result.pred_score.reshape(-1)[0]), result.anomaly_map.numpy()

        benchmark(predict_torch, data, output, "torch", (weight_dir / f"{args.product}.pt").stat().st_size)
    elif args.stage == "openvino":
        import openvino as ov

        path = output / "weights/openvino/model.xml"
        compiled = ov.Core().compile_model(path, "CPU", {"INFERENCE_PRECISION_HINT": "f32",
                                                        "INFERENCE_NUM_THREADS": THREADS,
                                                        "PERFORMANCE_HINT": "LATENCY"})
        score = compiled.output("pred_score")
        spatial = compiled.output("anomaly_map")

        def predict_ov(batch):
            result = compiled(batch)
            return float(result[score].reshape(-1)[0]), result[spatial]

        benchmark(predict_ov, data, output, "openvino", path.stat().st_size + path.with_suffix(".bin").stat().st_size)
    else:
        return compare(output, receipt)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
