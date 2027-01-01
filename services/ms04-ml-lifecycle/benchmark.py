"""Qualify Gold cohorts, run a sequential CPU benchmark and track results."""

import argparse
import csv
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from time import time

from tracking import Tracking

REPO = Path(__file__).resolve().parents[2]
WORKER = REPO / "services/ms02-computer-vision/benchmark"
EVIDENCE = REPO / "evidence/ms04-l07"
RUNNER = os.environ.get("VQ_PYTHON", "python")
IMAGE = os.environ.get("VQ_BENCH_IMAGE", "vq360-ms02-base:cpu")
REGISTRY = REPO / "services/ms03-data-engineering/tracking"
sys.path.insert(0, str(WORKER))
from common import canonical_json, read_json, sha256, write_json  # noqa: E402


def docker(*args, **kwargs):
    return subprocess.run(["docker", *args], text=True, **kwargs)


def mount(path, target, readonly=True):
    path = Path(path).resolve(strict=True)
    mode = ",readonly" if readonly else ""
    return ["--mount", f"type=bind,source={path.as_posix()},target={target}{mode}"]


def confined(path, base):
    resolved = path.resolve(strict=True)
    if not resolved.is_relative_to(base.resolve(strict=True)) or path.is_symlink():
        raise ValueError(f"Unexpected benchmark input: {path.name}")
    return resolved


def prepare(product, gold_roots, output, image):
    dataset = f"mvtec_ad-{product}"
    registry = REGISTRY / dataset / "release.json"
    version = read_json(registry)["versions"]["gold"]
    if not re.fullmatch(r"[0-9a-f]{64}", version):
        raise ValueError("Invalid pinned Gold version")
    root = next((base for base in gold_roots if (base / dataset / version).is_dir()), None)
    if root is None:
        raise FileNotFoundError(f"Missing pinned Gold release for {product}")
    bundle = confined(root / dataset / version, root)
    destination = output / "cohorts" / product
    destination.mkdir(parents=True, exist_ok=True)
    inputs = ("checksums.json", "provenance.json", "train.parquet", "validation.parquet")
    binds = [*mount(WORKER, "/code"), *mount(registry, "/inputs/release.json"),
             *mount(destination, "/output", readonly=False)]
    for name in inputs:
        binds.extend(mount(confined(bundle / name, bundle), f"/inputs/{name}"))
    docker("run", "--rm", "--network", "none", "--read-only", "--no-healthcheck", "--cap-drop=ALL",
           *binds, "--entrypoint", RUNNER, image, "/code/gold.py", product, check=True, timeout=90)
    print(f"Gold verified for {product}: {version}", flush=True)
    return destination / "cohort.json"


def process_state(name):
    result = docker("inspect", "--format", "{{json .State}}", name, capture_output=True, timeout=15)
    return json.loads(result.stdout) if result.returncode == 0 else None


def launch(name, source, cohort, weights, attempt, config, image, model, smoke):
    binds = [*mount(WORKER, "/code"), *mount(cohort, "/input/cohort.json"), *mount(source, "/images"),
             *mount(attempt, "/output", readonly=False)]
    if model != "baseline":
        binds.extend(mount(weights, "/weights/resnet18-f37072fd.pth"))
    memory = f"{config['memory_gib']}g"
    docker("create", "--name", name, "--network", "none", "--read-only", "--no-healthcheck",
           "--cap-drop=ALL", "--security-opt=no-new-privileges", "--pids-limit=256",
           "--memory", memory, "--memory-swap", memory, "--cpus", str(config["cpu_threads"]),
           "--tmpfs", "/tmp:size=256m,mode=1777", "--env", "PYTHONPATH=/code",
           "--env", "PYTHONDONTWRITEBYTECODE=1", "--env", "CUDA_VISIBLE_DEVICES=",
           "--env", "OMP_NUM_THREADS=4", "--env", "OPENBLAS_NUM_THREADS=4",
           "--env", "MPLCONFIGDIR=/tmp/matplotlib", *binds,
           "--entrypoint", RUNNER, image, "/code/worker.py", model, *(["--smoke"] if smoke else []),
           check=True, capture_output=True, timeout=40)
    proof = json.loads(docker("inspect", name, check=True, capture_output=True, timeout=15).stdout)[0]
    targets = {"/code", "/input/cohort.json", "/images", "/output"}
    if model != "baseline":
        targets.add("/weights/resnet18-f37072fd.pth")
    actual = {item["Destination"] for item in proof["Mounts"]}
    if (actual != targets or proof["HostConfig"]["NetworkMode"] != "none"
            or any(item["RW"] and item["Destination"] != "/output" for item in proof["Mounts"])):
        raise ValueError("Training container has unexpected access")
    write_json(attempt / "isolation.json", {
        "mounts": [{"source": mount_info["Source"], "target": mount_info["Destination"], "write": mount_info["RW"]}
                   for mount_info in proof["Mounts"]],
        "network": "none", "memory_bytes": proof["HostConfig"]["Memory"],
        "cpu_quota": proof["HostConfig"]["NanoCpus"], "container": name,
    })
    docker("start", name, check=True, capture_output=True, timeout=35)


def collect(name, destination, timeout):
    status = docker("wait", name, capture_output=True, check=True, timeout=max(timeout, 1))
    docker("logs", name, stdout=destination, stderr=subprocess.STDOUT, timeout=20)
    return int(status.stdout.strip())


def validated_result(attempt):
    result = read_json(attempt / "result.json")
    for filename, description in read_json(attempt / "checksums.json").items():
        artifact = attempt / filename
        if (artifact.parent != attempt or artifact.stat().st_size != description["size"]
                or sha256(artifact) != description["sha256"]):
            raise ValueError("Saved benchmark artifact differs from its receipt")
    return result


def record_run(tracking, experiment, request, source, cohort, weights, config, image, output):
    product, model, smoke = request["product"], request["model"], request["smoke"]
    identity = {field: value for field, value in request.items() if field != "git_commit"}
    key = hashlib.sha256(canonical_json(identity)).hexdigest()
    work = output / ("smoke" if smoke else "runs") / product / model / key
    work.mkdir(parents=True, exist_ok=True)
    state_file = work / "current.json"
    current = read_json(state_file) if state_file.exists() else None
    tags = {"git_commit": request["git_commit"], "source_fingerprint": request["source_fingerprint"],
            "product": product, "model": model, "smoke": smoke, "benchmark_key": key}
    if current is not None:
        run = tracking.get(current["run_id"])["info"]
        attempt = work / current["run_id"]
        if run["status"] == "FINISHED":
            result = validated_result(attempt)
            print(f"Reused finished {product} {model}: {run['run_id']}", flush=True)
            return {"request": read_json(attempt / "request.json"), "result": result,
                    "run_id": run["run_id"], "attempt": str(attempt)}
        if run["status"] in {"FAILED", "KILLED"}:
            current = None
    if current is None:
        run = tracking.create(experiment, f"{product}-{model}" + ("-smoke" if smoke else ""), tags)
        current = {"run_id": run["run_id"], "started": time()}
        attempt = work / current["run_id"]
        attempt.mkdir()
        write_json(attempt / "request.json", request)
        write_json(state_file, current)
    request = read_json(attempt / "request.json")
    name = "vq360-l07-" + run["run_id"]
    if not (attempt / "result.json").exists():
        state = process_state(name)
        try:
            if state is None:
                launch(name, source, cohort, weights, attempt, config, image, model, smoke)
            elif state["Status"] == "created":
                if not (attempt / "isolation.json").is_file():
                    tracking.status(run["run_id"], "KILLED")
                    raise RuntimeError("Interrupted before mount attestation")
                docker("start", name, check=True, capture_output=True, timeout=35)
            with (attempt / "worker.log").open("w", encoding="utf-8") as log:
                code = collect(name, log, config["timeout_seconds"] - (time() - current["started"]))
            if code != 0:
                status = process_state(name) or {}
                oom = status.get("OOMKilled", False)
                write_json(attempt / "failure.json", {"exit_code": code, "oom": oom})
                tracking.upload(run, attempt / "failure.json")
                tracking.upload(run, attempt / "worker.log")
                tracking.status(run["run_id"], "KILLED" if code in {130, 137, 143} and not oom else "FAILED")
                raise RuntimeError(f"{product} {model}: container exit {code}")
        except (subprocess.TimeoutExpired, KeyboardInterrupt):
            docker("stop", "--time", "5", name, capture_output=True, timeout=20)
            tracking.status(run["run_id"], "KILLED")
            raise
        except subprocess.CalledProcessError:
            tracking.status(run["run_id"], "FAILED")
            raise
    if not (attempt / "worker.log").is_file():
        with (attempt / "worker.log").open("w", encoding="utf-8") as log:
            docker("logs", name, stdout=log, stderr=subprocess.STDOUT, check=True, timeout=20)
    result = validated_result(attempt)
    release = result["release"]
    params = {
        "product": product, "model": model, "seed": config["seed"], "resolution": config["size"],
        "gold_version": release["versions"]["gold"], "source_dvc": release["pointers"]["source"],
        "gold_dvc": release["pointers"]["gold"], "git_commit": request["git_commit"],
        "cpu_threads": config["cpu_threads"],
        "memory_gib": config["memory_gib"], "quantile": config["normal_quantile"], "decision_rule": "score > threshold",
        "source_fingerprint": request["source_fingerprint"], "cpu_image": image,
        **{key: json.dumps(value) for key, value in config["models"][model].items()},
    }
    tracking.log(run["run_id"], params, result["metrics"])
    for filename in [*result["artifacts"], "isolation.json", "request.json", "worker.log"]:
        tracking.upload(run, attempt / filename)
    tracking.status(run["run_id"], "FINISHED")
    print(f"Validated {product} {model}: {run['run_id']}", flush=True)
    return {"request": request, "result": result, "run_id": run["run_id"], "attempt": str(attempt)}


def freeze(output, reports):
    expected = {(product, model) for product in ("bottle", "metal_nut", "screw")
                for model in ("baseline", "patchcore", "padim")}
    if {(report["request"]["product"], report["request"]["model"]) for report in reports} != expected:
        return
    manifest = {
        "schema": 1, "purpose": "L08 evaluation only", "seed": 42,
        "configuration": read_json(WORKER / "config.json"),
        "preprocessing": "RGB, PIL bilinear resize to 256 × 256, ImageNet mean/std for Anomalib",
        "threshold_rule": "score > frozen threshold",
        "runs": [{"request": report["request"], "run_id": report["run_id"],
                  "release": report["result"]["release"],
                  "threshold": report["result"]["metrics"]["threshold"], "artifact_sha256": read_json(
                      Path(report["attempt"]) / "checksums.json"),
                  "pixel_threshold": report["result"]["metrics"].get("pixel_threshold")} for report in reports],
    }
    frozen = output / "frozen-l08.json"
    if frozen.exists() and read_json(frozen) != manifest:
        raise ValueError("Refused to overwrite an existing frozen L08 manifest")
    write_json(frozen, manifest)
    with (output / "comparison.csv").open("w", newline="", encoding="utf-8") as file:
        metrics = sorted({key for report in reports for key in report["result"]["metrics"]})
        writer = csv.DictWriter(file, fieldnames=["product", "model", "run_id", *metrics])
        writer.writeheader()
        for report in reports:
            writer.writerow({"product": report["request"]["product"], "model": report["request"]["model"],
                             "run_id": report["run_id"], **report["result"]["metrics"]})


def main():
    config = read_json(WORKER / "config.json")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--product", action="append", choices=config["products"])
    parser.add_argument("--model", action="append", choices=config["models"])
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--preflight-only", action="store_true")
    parser.add_argument("--output", type=Path, default=EVIDENCE)
    parser.add_argument("--datasets", type=Path, default=REPO / "datasets")
    parser.add_argument("--gold", action="append", type=Path)
    parser.add_argument("--weights", type=Path, default=EVIDENCE / "weights/resnet18-f37072fd.pth")
    args = parser.parse_args()
    products = list(dict.fromkeys(args.product or list(config["products"])))
    models = list(dict.fromkeys(args.model or list(config["models"])))
    if not args.preflight_only and any(model != "baseline" for model in models):
        if sha256(args.weights) != config["resnet18_sha256"]:
            raise ValueError("ResNet18 backbone weights differ from the pinned SHA-256")
    image = docker("image", "inspect", "--format", "{{.Id}}", IMAGE, capture_output=True, check=True).stdout.strip()
    gold_roots = args.gold or [REPO / f"evidence/ms03-{lot}/gold" for lot in ("l06", "l04")]
    cohorts = {product: prepare(product, gold_roots, args.output, image) for product in products}
    if args.preflight_only:
        return
    git_commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO, text=True).strip()
    roots = [*WORKER.glob("*.py"), WORKER / "config.json", Path(__file__), Path(__file__).with_name("tracking.py")]
    fingerprint = hashlib.sha256(canonical_json({file.name: sha256(file) for file in roots})).hexdigest()
    tracking = Tracking("http://127.0.0.1:5504")
    experiment = tracking.experiment("vq360-l07-smoke" if args.smoke else "vq360-l07")
    reports = []
    failures = []
    for model in models:
        for product in products:
            source = args.datasets.resolve(strict=True) / product / "train" / "good"
            if confined(source, args.datasets) != source:
                raise ValueError("The train mount must resolve to its canonical category train/good path")
            cohort = cohorts[product]
            request = {"product": product, "model": model, "seed": config["seed"], "smoke": args.smoke,
                       "hyperparameters": config["models"][model], "image": image, "git_commit": git_commit,
                       "source_fingerprint": fingerprint, "cohort_sha256": sha256(cohort)}
            try:
                reports.append(record_run(
                    tracking, experiment, request, source, cohort, args.weights, config, image, args.output,
                ))
            except (RuntimeError, subprocess.SubprocessError) as exc:
                failures.append(f"{product}/{model}: {exc}")
                print(f"Benchmark failed for {failures[-1]}", file=sys.stderr, flush=True)
    if failures:
        raise SystemExit(1)
    if not args.smoke:
        freeze(args.output, reports)


if __name__ == "__main__":
    main()
