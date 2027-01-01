"""Lock the L07 evidence and qualify frozen models on Gold test cohorts."""

import argparse
import hashlib
import json
import re
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter

from benchmark import (
    EVIDENCE,
    IMAGE,
    REGISTRY,
    REPO,
    RUNNER,
    WORKER,
    canonical_json,
    docker,
    mount,
    read_json,
    sha256,
    write_json,
)
from evaluation.report import report
from tracking import Tracking

BASE = "55cdbf84983e7a43b04cb33191a80d74dee07489"
FROZEN = "61544055326a6d967bd94a12826062593adfe68102566a4b49e8651acde9d619"
ROOT = Path(__file__).resolve().parent
EVAL = ROOT / "evaluation"
PROTOCOL = ROOT / "docs/l08-evaluation.md"
EXPERIMENT = "vq360-l08-scientific-evaluation"
GOLD_FILES = ("test-official.parquet", "test-primary.parquet", "leakage.json", "checksums.json")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def pinned_json(path, value):
    if path.exists():
        require(read_json(path) == value, f"Existing receipt differs: {path.name}")
    else:
        write_json(path, value)


def remote_sha(tracking, info, filename):
    with tracking.opener.open(tracking.artifact_url(info, filename), timeout=90) as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def preflight(tracking, source, output):
    frozen_path = source / "frozen-l08.json"
    require(sha256(frozen_path) == FROZEN, "The L07 freeze has changed")
    frozen = read_json(frozen_path)
    config = frozen["configuration"]
    require(config == read_json(WORKER / "config.json"), "The adapter configuration has changed")
    require(frozen["threshold_rule"] == "score > frozen threshold", "Unexpected threshold rule")
    plan = read_json(EVAL / "plan.json")
    expected = {(product, model) for product in plan["products"] for model in config["models"]}
    pairs = {(entry["request"]["product"], entry["request"]["model"]) for entry in frozen["runs"]}
    require(pairs == expected and len(frozen["runs"]) == len(expected) == 9, "Unexpected frozen run roster")
    require(len({entry["run_id"] for entry in frozen["runs"]}) == 9, "Repeated frozen run ID")
    image = docker("image", "inspect", "--format", "{{.Id}}", IMAGE, capture_output=True, check=True).stdout.strip()
    subprocess.run(["git", "merge-base", "--is-ancestor", BASE, "HEAD"], cwd=REPO, check=True)
    files = [*WORKER.glob("*.py"), WORKER / "config.json", ROOT / "benchmark.py", ROOT / "tracking.py"]
    adapter_hashes = {file.name: sha256(file) for file in files}
    adapter_hash = hashlib.sha256(canonical_json(adapter_hashes)).hexdigest()
    qualification, jobs = [], []
    for run in frozen["runs"]:
        request = run["request"]
        product, model, run_id = request["product"], request["model"], run["run_id"]
        require(re.fullmatch(r"[a-f0-9]{32}", run_id), "Malformed L07 run ID")
        require(not request["smoke"] and request["image"] == image and request["source_fingerprint"] == adapter_hash
                and request["seed"] == frozen["seed"] == plan["seed"], f"L07 runtime provenance differs for {run_id}")
        location, = (source / "runs" / product / model).glob(f"*/{run_id}")
        require(read_json(location / "request.json") == request, f"Local request differs for {run_id}")
        model_file = location / ("model.joblib" if model == "baseline" else "model.pt")
        index = run["artifact_sha256"]
        require(read_json(location / "checksums.json") == index, f"Artifact index differs for {run_id}")
        for name, entry in index.items():
            artifact = location / name
            require(artifact.stat().st_size == entry["size"] and sha256(artifact) == entry["sha256"],
                    f"Local L07 artifact differs for {run_id}/{name}")
        configuration = read_json(location / "configuration.json")
        require(configuration["worker"] == config and configuration["candidate"] == model and not configuration["smoke"]
                and configuration["parameters"] == request["hyperparameters"] == config["models"][model],
                f"Frozen preprocessing or model configuration differs for {run_id}")
        release = run["release"]
        require(read_json(REGISTRY / release["dataset_id"] / "release.json") == release,
                f"Gold release differs for {run_id}")
        local = read_json(location / "result.json")
        remote = tracking.get(run_id)
        params = {row["key"]: row["value"] for row in remote["data"]["params"]}
        tags = {row["key"]: row["value"] for row in remote["data"]["tags"]}
        metrics = {row["key"]: row["value"] for row in remote["data"]["metrics"]}
        require(remote["info"]["status"] == "FINISHED" and tags.get("qualified_git_commit") == BASE
                and params["gold_version"] == release["versions"]["gold"]
                and params["source_dvc"] == release["pointers"]["source"]
                and params["gold_dvc"] == release["pointers"]["gold"]
                and params["source_fingerprint"] == adapter_hash and params["cpu_image"] == image
                and params["decision_rule"] == "score > threshold" and params["resolution"] == str(config["size"])
                and params["model"] == model and params["product"] == product
                and all(params[key] == json.dumps(value) for key, value in config["models"][model].items()),
                f"MLflow L07 provenance differs for {run_id}")
        require(local["release"] == release and local["metrics"] == metrics and metrics["threshold"] == run["threshold"]
                and metrics.get("pixel_threshold") == run["pixel_threshold"], f"L07 result differs for {run_id}")
        digest = index[model_file.name]["sha256"]
        require(remote_sha(tracking, remote["info"], model_file.name) == digest,
                f"Remote L07 weight differs for {run_id}")
        qualification.append({"frozen_run": run, "model_sha256": digest, "configuration": configuration,
                              "l07_metrics": metrics})
        jobs.append((product, model, model_file, qualification[-1]))
    lock = {"baseline_git": BASE, "frozen_sha256": FROZEN, "adapter_sha256": adapter_hash,
            "protocol_sha256": sha256(PROTOCOL), "image": image, "preprocessing": frozen["preprocessing"],
            "evaluator_sha256": {file.name: sha256(file) for file in
                                 [Path(__file__), *sorted(EVAL.glob("*.py")), EVAL / "plan.json"]},
            "plan": plan, "runs": qualification}
    file = output / "scientific-lock.json"
    pinned_json(file, lock)
    chronology = output / "preflight.json"
    if not chronology.exists():
        write_json(chronology, {"lock_sha256": sha256(file), "utc": datetime.now(UTC).isoformat(),
                                "verified_runs": 9, "test_files_opened": 0})
    require(read_json(chronology)["lock_sha256"] == sha256(file), "Preflight chronology belongs to a different lock")
    return lock, jobs


def run_stage(stage, output, product, image, release, model_file):
    started = perf_counter()
    args = ["run", "--rm", "--network", "none", "--read-only", "--no-healthcheck", "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges:true", "--cpus", "4", "--memory", "8g", "--memory-swap", "8g",
            "--pids-limit", "128", "--tmpfs", "/tmp:mode=1777", "-e", "PYTHONPATH=/adapter",
            "-e", "PYTHONDONTWRITEBYTECODE=1", "-e", "OPENBLAS_NUM_THREADS=4",
            "-e", "OMP_NUM_THREADS=4", "-e", "MPLCONFIGDIR=/tmp/matplotlib",
            *mount(WORKER, "/adapter"), *mount(EVAL, "/eval"), *mount(output / "job.json", "/job.json"),
            *mount(output, "/output", readonly=False)]
    raw = REPO / "datasets" / product
    if stage in {"predict", "metrics"}:
        args.extend(mount(raw / "test", "/data/test"))
    if stage in {"metrics", "replay"}:
        args.extend(mount(raw / "ground_truth", "/data/ground_truth"))
    if stage == "predict":
        gold = REPO / "evidence" / ("ms03-l04" if product == "bottle" else "ms03-l06") / "gold"
        bundle = gold / release["dataset_id"] / release["versions"]["gold"]
        for name in GOLD_FILES:
            args.extend(mount(bundle / name, f"/gold/{name}"))
        args.extend(mount(model_file, "/model"))
    with (output / f"{stage}.log").open("w", encoding="utf-8") as log:
        process = docker(*args, "--entrypoint", RUNNER, image, "/eval/worker.py", stage,
                         stdout=log, stderr=subprocess.STDOUT)
    write_json(output / f"{stage}-stage.json", {"exit_code": process.returncode, "seconds": perf_counter() - started})
    require(process.returncode == 0, f"{product}/{output.name} {stage} failed; see {output / (stage + '.log')}")


def tracked_metrics(payload):
    values = {"test_peak_rss_mib": payload["inference"]["peak_rss_mib"]}
    for name, result in payload["ranks"].items():
        for group in (result, result["confusion"], result["pixel"] or {}):
            values.update({f"{name}.{key}": val for key, val in group.items() if isinstance(val, (float, int))})
        for key, interval in result["ci95"].items():
            if interval is not None:
                values[f"{name}.{key}.ci95_lower"], values[f"{name}.{key}.ci95_upper"] = interval
    return values


def track(tracking, experiment, output, lockfile):
    job = read_json(output / "job.json")
    frozen = job["frozen_run"]
    product, model = frozen["request"]["product"], frozen["request"]["model"]
    receipt = output / "mlflow.json"
    tags = {"l07_run_id": frozen["run_id"], "scientific_lock_sha256": job["lock_sha256"],
            "purpose": "official-test-evaluation"}
    if receipt.exists():
        info = tracking.get(read_json(receipt)["run_id"])["info"]
        require(info["experiment_id"] == experiment, "Evaluation run belongs to another experiment")
    else:
        info = tracking.create(experiment, f"{product}/{model}", tags)
        write_json(receipt, {"run_id": info["run_id"], "experiment_id": experiment})
    if info["status"] != "FINISHED":
        params = {"product": product, "model": model, "l07_run_id": frozen["run_id"],
                  "gold_version": frozen["release"]["versions"]["gold"], "weight_sha256": job["model_sha256"],
                  "threshold": frozen["threshold"], "pixel_threshold": frozen["pixel_threshold"],
                  "protocol_sha256": job["protocol_sha256"]}
        tracking.log(info["run_id"], params, tracked_metrics(read_json(output / "metrics.json")))
        for artifact in artifacts(output, lockfile):
            tracking.upload(info, artifact)
        tracking.status(info["run_id"], "FINISHED")
    return info["run_id"]


def artifacts(output, lockfile):
    names = ["job.json", "metrics.json", "examples.json", "curves.png", "replay.json", "predictions.json",
             "inference.json", "prediction-checksums.json", "predict-stage.json", "metrics-stage.json",
             "replay-stage.json"]
    payload = read_json(output / "prediction-checksums.json")
    require(all(sha256(output / name) == digest for name, digest in payload.items()), "Saved predictions have changed")
    names.extend(["maps.npy"] if "maps.npy" in payload else [])
    return [lockfile, PROTOCOL, *[output / name for name in names], *sorted(output.glob("example-*.png"))]


def verify_persistence(tracking, output, jobs):
    proof = []
    for product, model, _, job in jobs:
        destination = output / "runs" / product / model
        run = tracking.get(read_json(destination / "mlflow.json")["run_id"])
        persisted = {row["key"]: row["value"] for row in run["data"]["metrics"]}
        metrics = tracked_metrics(read_json(destination / "metrics.json"))
        tags = {row["key"]: row["value"] for row in run["data"]["tags"]}
        require(run["info"]["status"] == "FINISHED" and persisted == metrics
                and tags.get("l07_run_id") == job["frozen_run"]["run_id"], "Persisted run metadata differs")
        verified = {}
        for artifact in artifacts(destination, output / "scientific-lock.json"):
            digest = sha256(artifact)
            require(remote_sha(tracking, run["info"], artifact.name) == digest,
                    f"Remote artifact differs: {artifact.name}")
            verified[artifact.name] = digest
        proof.append({"product": product, "model": model, "run_id": run["info"]["run_id"],
                      "artifacts": verified, "metrics_count": len(metrics)})
    write_json(output / "persistence.json", proof)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--l07", type=Path, default=EVIDENCE)
    parser.add_argument("--output", type=Path, default=REPO / "evidence/ms04-l08")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--lock-only", action="store_true")
    mode.add_argument("--verify-persistence", action="store_true")
    options = parser.parse_args()
    output = options.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    tracking = Tracking("http://127.0.0.1:5504")
    lock, jobs = preflight(tracking, options.l07.resolve(), output)
    lockfile = output / "scientific-lock.json"
    if options.lock_only:
        print(f"Pre-test lock: {sha256(lockfile)} (9 runs)", flush=True)
        return
    if options.verify_persistence:
        verify_persistence(tracking, output, jobs)
        print("Verified 9 MLflow runs and all uploaded artifacts", flush=True)
        return
    experiment = tracking.experiment(EXPERIMENT)
    opened = output / "execution-start.json"
    if not opened.exists():
        write_json(opened, {"utc": datetime.now(UTC).isoformat(), "lock_sha256": sha256(lockfile)})
    for product, model, model_file, job in jobs:
        destination = output / "runs" / product / model
        destination.mkdir(parents=True, exist_ok=True)
        pinned_json(destination / "job.json", {**job, "lock_sha256": sha256(lockfile),
                                               "protocol_sha256": lock["protocol_sha256"]})
        for stage, sentinels in (("predict", ("prediction-checksums.json",)),
                                 ("metrics", ("metrics.json", "examples.json", "curves.png")),
                                 ("replay", ("replay.json",))):
            if not all((destination / name).is_file() for name in sentinels):
                print(f"{product}/{model} {stage}", flush=True)
                run_stage(stage, destination, product, lock["image"], job["frozen_run"]["release"], model_file)
            require(read_json(destination / f"{stage}-stage.json")["exit_code"] == 0, f"Failed stage: {stage}")
        replay = read_json(destination / "replay.json")
        require(replay["matched"] and replay["metrics_sha256"] == sha256(destination / "metrics.json"),
                "Replay receipt differs from the saved metrics")
        run_id = track(tracking, experiment, destination, lockfile)
        print(f"{product}/{model}: {tracking.origin}/#/experiments/{experiment}/runs/{run_id}", flush=True)
    preflight(tracking, options.l07.resolve(), output)
    report(output, jobs, lock, tracking.origin)


if __name__ == "__main__":
    main()
