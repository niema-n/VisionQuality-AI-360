"""L15C.2 on this machine: YOLO26n on CPU (no CUDA, no XPU), gated, resumable, tracked, exportable to OpenVINO.

  local_train.py resources
  local_train.py draft-receipt --draft qualification.draft.json --out qualification.local.draft.json
  local_train.py plan|benchmark|train --receipt R --bundle-zip Z --bundle-dir D --out RUNS [--execute]
  local_train.py estimate --seconds S --images N [--train-list L --valid V --epochs E]
  local_train.py export-openvino --run RUNS/l15c2/exploratory-cpu [--int8]

Why CPU: the machine has an Intel Iris Xe iGPU (driver 32.0.101.7088) and no NVIDIA GPU. PyTorch's XPU backend lists Arc
and Core Ultra graphics as verified hardware, not Iris Xe, and validates against newer drivers, so XPU is not tried.
Initial configuration: imgsz 416, batch 4, workers 2, device cpu, the existing 2,809-image bundle (train, valid).

Nothing trains without a signed receipt: `plan` (default) only prints; `benchmark` and `train` need --execute AND the
local preflight (exploratory_preflight --local) to be ready, i.e. every gate GO written by a person, the budget set from
the benchmark, bundle digest and partitions verified. The benchmark is one epoch on a fraction of the train list, to
estimate the duration and the memory; it is a training run and is gated like one. Tracking: MLflow in a local file store
under the run folder (the MS04 tracking server is not touched). Checkpoints: every epoch (`save_period=1`) plus
last.pt/best.pt; re-running `train` resumes from last.pt. After training: OpenVINO export, optionally INT8.
"""

# ruff: noqa: E501  (fmt: skip dict literals keep their natural width)
from __future__ import annotations

import argparse
import ctypes
import json
import math
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import class_balance as cb  # noqa: E402
import exploratory_preflight as pf  # noqa: E402

DEFAULTS = {"imgsz": 416, "batch": 4, "workers": 2, "device": "cpu", "epochs": 30, "patience": 10, "save_period": 1}
MIN_FREE_GB = 8.0
MIN_DISK_GB = 10.0
RUN_NAME = "exploratory-cpu"


# ---- resources -------------------------------------------------------------------------------------------------
def memory_gb() -> tuple[float, float]:
    """(total, available) physical memory in GB."""

    class Status(ctypes.Structure):
        _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total", ctypes.c_ulonglong),
                    ("free", ctypes.c_ulonglong), ("pt", ctypes.c_ulonglong), ("pf", ctypes.c_ulonglong),
                    ("vt", ctypes.c_ulonglong), ("vf", ctypes.c_ulonglong), ("ext", ctypes.c_ulonglong)]  # fmt: skip

    status = Status()
    status.length = ctypes.sizeof(Status)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))  # type: ignore[attr-defined]
    return status.total / 1024**3, status.free / 1024**3


def to_gb(text: str) -> float:
    number, unit = re.match(r"([\d.,]+)\s*([KMG]i?B)", text.strip()).groups()  # type: ignore[union-attr]
    value = float(number.replace(",", "."))
    return value * {"K": 1 / 1024**2, "M": 1 / 1024, "G": 1}[unit[0]]


def parse_docker_stats(text: str) -> list[tuple[str, float]]:
    """`docker stats --no-stream --format '{{.Name}} {{.MemUsage}}'` -> [(name, used GB)], largest first."""
    rows = []
    for line in text.splitlines():
        parts = line.split(" ", 1)
        if len(parts) == 2 and "/" in parts[1]:
            rows.append((parts[0], round(to_gb(parts[1].split("/")[0]), 2)))
    return sorted(rows, key=lambda r: -r[1])


def parse_ollama_ps(text: str) -> list[str]:
    """Names of the models Ollama keeps loaded (RAM or VRAM) according to `ollama ps`."""
    return [line.split()[0] for line in text.splitlines()[1:] if line.strip()]


def resource_report(total: float, free: float, containers: list[tuple[str, float]], loaded: list[str],
                    need_gb: float = MIN_FREE_GB, disk_free: float = 999.0, cpus: int = 0) -> dict:  # fmt: skip
    advice = []
    if disk_free < MIN_DISK_GB:
        advice.append(f"only {disk_free:.1f} GB of disk free, {MIN_DISK_GB:.0f} GB wanted for checkpoints and exports")
    if free < need_gb:
        advice.append(f"only {free:.1f} GB free, {need_gb:.0f} GB wanted: free memory before the run")
    if loaded:
        advice.append(f"Ollama keeps {loaded} loaded: `ollama stop <model>` frees it (not done here)")
    heavy = [(n, g) for n, g in containers if g >= 1.0]
    if free < need_gb and heavy:
        advice.append(
            "largest containers (stop none of them without asking): " + ", ".join(f"{n} {g} GB" for n, g in heavy[:4])
        )
    return {"ram_total_gb": round(total, 1), "ram_free_gb": round(free, 1), "docker_containers_gb": round(sum(g for _, g in containers), 1),
            "docker_top": containers[:5], "ollama_loaded_models": loaded, "enough_for_training": free >= need_gb and disk_free >= MIN_DISK_GB,
            "disk_free_gb": round(disk_free, 1), "cpu_threads": cpus, "advice": advice}  # fmt: skip


def run_text(*command: str) -> str:
    try:
        return subprocess.run(command, capture_output=True, text=True, timeout=30, check=False).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def collect_resources() -> dict:
    total, free = memory_gb()
    stats = parse_docker_stats(run_text("docker", "stats", "--no-stream", "--format", "{{.Name}} {{.MemUsage}}"))
    disk = shutil.disk_usage(Path(__file__).resolve().anchor or ".").free / 1024**3
    return resource_report(
        total, free, stats, parse_ollama_ps(run_text("ollama", "ps")), disk_free=disk, cpus=os.cpu_count() or 0
    )


# ---- receipt, estimate, plan -------------------------------------------------------------------------------------
def local_receipt(draft: dict) -> dict:
    """The local variant of an exploratory draft: same gates and digests, CPU configuration, budget still unset."""
    receipt = json.loads(json.dumps(draft))
    receipt.update({**{k: v for k, v in DEFAULTS.items() if k in ("imgsz", "batch", "workers", "epochs", "patience")},
                    "compute": "local_cpu", "max_hours": None, "benchmark_fraction": 0.1,
                    "note": "DRAFT: set max_hours from the benchmark, then sign every gate. Exploration only."})  # fmt: skip
    return receipt


def estimate(seconds: float, images: int, train_list: int = 2509, valid: int = 496, epochs: int = 30,
             val_factor: float = 0.35) -> dict:  # fmt: skip
    """Extrapolate a full run from a benchmark that trained `images` images in `seconds` (validation ~35 % of a train image)."""
    per_image = seconds / max(images, 1)
    epoch = per_image * train_list + per_image * val_factor * valid
    return {"seconds_per_train_image": round(per_image, 3), "minutes_per_epoch": round(epoch / 60, 1),
            "hours_total": round(epoch * epochs / 3600, 1), "epochs": epochs,
            "suggested_max_hours": math.ceil(epoch * epochs / 3600 * 1.15)}  # fmt: skip


def verify_dir_matches_zip(archive: Path, bundle_dir: Path) -> list[str]:
    """The unpacked folder used for training must be exactly the qualified ZIP: same files, same SHA-256, nothing extra."""
    import hashlib  # noqa: PLC0415
    import zipfile  # noqa: PLC0415

    problems = []
    with zipfile.ZipFile(archive) as z:
        members = {i.filename: i for i in z.infolist() if not i.is_dir()}
        on_disk = {p.relative_to(bundle_dir).as_posix() for p in bundle_dir.rglob("*") if p.is_file()}
        problems += [f"not in the folder: {n}" for n in sorted(set(members) - on_disk)[:3]]
        problems += [f"not in the ZIP: {n}" for n in sorted(on_disk - set(members))[:3]]
        for name in sorted(set(members) & on_disk):
            if hashlib.sha256(z.read(name)).digest() != hashlib.sha256((bundle_dir / name).read_bytes()).digest():
                problems.append(f"differs from the ZIP: {name}")
                if len(problems) > 5:
                    break
    return problems


def image_classes(bundle_dir: Path, split: str) -> dict[str, set[int]]:
    found = {}
    for key, row in _groups(bundle_dir).items():
        if row["split"] == split:
            label = bundle_dir / split / "labels" / (Path(key).stem + ".txt")
            found[str((bundle_dir / key).resolve())] = {
                int(ln.split()[0]) for ln in label.read_text().splitlines() if ln.strip()
            }
    return found


def stratified_subset(images: dict[str, set[int]], fraction: float, min_per_class: int, seed: int = 42) -> dict:
    """A deterministic subset that keeps every class present (at least min_per_class images each) near `fraction`."""
    import random  # noqa: PLC0415

    rng = random.Random(seed)
    names = sorted(images)
    rng.shuffle(names)
    chosen: dict[str, set[int]] = {}
    count: dict[int, int] = {}
    for name in names:  # first pass: fill the per-class quotas
        if any(count.get(c, 0) < min_per_class for c in images[name]):
            chosen[name] = images[name]
            for c in images[name]:
                count[c] = count.get(c, 0) + 1
    target = round(len(images) * fraction)
    for name in names:
        if len(chosen) >= target:
            break
        chosen.setdefault(name, images[name])
    return chosen


def write_list(path: Path, images: dict) -> None:
    path.write_text("\n".join(sorted(images)) + "\n", encoding="utf-8")


def calibration_problems(list_file: Path, bundle_dir: Path) -> list[str]:
    """INT8 calibration images must all be TRAIN images of the bundle."""
    train = (bundle_dir / "train" / "images").resolve()
    lines = [ln for ln in list_file.read_text(encoding="utf-8").splitlines() if ln.strip()]
    bad = [ln for ln in lines if train not in Path(ln).resolve().parents]
    return (
        [f"{len(bad)} calibration images are not in train, e.g. {bad[0]}"] if bad else ([] if lines else ["empty list"])
    )


def make_view(bundle_dir: Path, view: Path) -> Path:
    """A hard-linked working copy of the qualified folder. Ultralytics writes `labels.cache` next to the labels; with
    the view those files land here and the qualified folder (and its match with the ZIP) is never touched."""
    for path in sorted(p for p in bundle_dir.rglob("*") if p.is_file()):
        target = view / path.relative_to(bundle_dir)
        if target.exists():
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.link(path, target)
        except OSError:
            shutil.copyfile(path, target)
    return view


def guard_reason(used_s: float, budget_s: float, free_gb: float, rss_gb: float, min_free_gb: float, max_rss_gb: float):
    """Why a running job must stop now, or None: time budget spent, system RAM too low, or the job's tree too large."""
    if budget_s and used_s >= budget_s:
        return "time budget spent"
    if free_gb < min_free_gb:
        return f"free RAM {free_gb:.1f} GB under the {min_free_gb:.1f} GB floor"
    if rss_gb > max_rss_gb:
        return f"process tree {rss_gb:.1f} GB over the {max_rss_gb:.1f} GB limit"
    return None


def train_plan(receipt: dict, bundle_dir: Path, out: Path, benchmark: bool = False) -> dict:
    """Write the lists and data files in their own folder (benchmark and train never share one); return the call."""
    seed = int(receipt.get("seed", 42))
    work = out / "l15c2" / ("benchmark" if benchmark else "train")
    work.mkdir(parents=True, exist_ok=True)
    bundle_dir = make_view(bundle_dir, work / "dataset")
    train_images = image_classes(bundle_dir, "train")
    valid_images = image_classes(bundle_dir, "valid")
    balance = receipt.get("washer_balance", {"threshold": 0.3, "max_repeat": 3})
    fraction = float(receipt.get("benchmark_fraction", 0.1))
    if benchmark:  # representative of the four classes, in train and in valid
        train_images = stratified_subset(train_images, fraction, 20, seed)
        valid_images = stratified_subset(valid_images, fraction, 10, seed)
    paths, report = cb.balanced_train_list(train_images, balance["threshold"], balance["max_repeat"], seed)
    (work / "train_balanced.txt").write_text("\n".join(paths) + "\n", encoding="utf-8")
    names = receipt["class_map"]
    root = bundle_dir.resolve().as_posix()
    if benchmark:
        write_list(work / "valid_benchmark.txt", valid_images)
        val = (work / "valid_benchmark.txt").resolve().as_posix()
    else:
        val = "valid/images"
    train_file = (work / "train_balanced.txt").resolve().as_posix()
    (work / "exploratory.yaml").write_text(
        f"path: {root}\ntrain: {train_file}\nval: {val}\nnames: {names}\n", encoding="utf-8"
    )
    if not benchmark:  # INT8 calibration: train images only, stratified, never valid
        write_list(
            work / "calibration_train.txt", stratified_subset(image_classes(bundle_dir, "train"), 0.12, 20, seed)
        )
        listed = (work / "calibration_train.txt").resolve().as_posix()
        (work / "calibration.yaml").write_text(
            f"path: {root}\ntrain: {listed}\nval: {listed}\nnames: {names}\n", encoding="utf-8"
        )
    train = {
        "data": str(work / "exploratory.yaml"),
        "imgsz": int(receipt.get("imgsz", DEFAULTS["imgsz"])),
        "batch": int(receipt.get("batch", DEFAULTS["batch"])),
        "workers": int(receipt.get("workers", DEFAULTS["workers"])),
        "device": "cpu",
        "epochs": 1 if benchmark else int(receipt.get("epochs", DEFAULTS["epochs"])),
        "patience": int(receipt.get("patience", DEFAULTS["patience"])),
        "save_period": 1, "seed": seed, "project": str(work.resolve()), "name": "run", "exist_ok": True,
        "deterministic": True, "flipud": 0.5, "fliplr": 0.5, "degrees": 0.0, "plots": True, "val": True,
    }  # fmt: skip
    last = work / "run" / "weights" / "last.pt"
    return {
        "train_args": train,
        "weights": str(last) if last.is_file() else receipt.get("weights", "yolo26n.pt"),
        "resume": last.is_file(), "train_list": len(paths), "valid_images": len(valid_images), "benchmark": benchmark,
        "classes_in_train_list": sorted({c for v in train_images.values() for c in v}), "balance": report,
        "budget_seconds": float(receipt.get("max_hours") or 0) * 3600,
        "min_free_gb": float(receipt.get("min_free_gb", 2.0)), "max_rss_gb": float(receipt.get("max_rss_gb", 6.0)),
        "mlflow": {
            **mlflow_locations(out / "l15c2" / "mlflow"),
            "experiment": "l15c2-benchmark" if benchmark else "l15c2-exploratory-cpu",
        },
        "work_dir": str(work),
    }  # fmt: skip


def _groups(bundle_dir: Path) -> dict:
    import csv  # noqa: PLC0415

    with (bundle_dir / "groups.csv").open(encoding="utf-8", newline="") as handle:
        return {r["image"]: r for r in csv.DictReader(handle)}


def full_run_estimate(result: dict, train_list: int, valid: int, epochs: int) -> dict:
    """The whole run from a benchmark epoch: training and validation seconds per image, measured apart."""
    per_train = result["train_seconds"] / max(result["train_list"], 1)
    per_valid = result["val_seconds"] / max(result["valid_images"], 1)
    epoch = per_train * train_list + per_valid * valid
    return {"minutes_per_epoch": round(epoch / 60, 1), "hours_total": round(epoch * epochs / 3600, 1), "epochs": epochs,
            "suggested_max_hours": math.ceil(epoch * epochs / 3600 * 1.15)}  # fmt: skip


def benchmark_problems(result: dict | None, receipt: dict, train_list: int, valid: int) -> list[str]:
    """Why the full training may not start: the benchmark is missing, was cut short, used too much memory, left a
    class out, or the whole run would not fit the receipt's time budget."""
    if not result or not result.get("benchmark"):
        return ["no successful benchmark result: run the benchmark first"]
    problems = []
    if result.get("stopped_because"):
        problems.append(f"the benchmark was stopped: {result['stopped_because']}")
    if result.get("train_seconds", 0) <= 0 or result.get("val_seconds", 0) <= 0:
        problems.append("the benchmark did not time both training and validation")
    if sorted(result.get("classes_in_train_list", [])) != [0, 1, 2, 3]:
        problems.append("the benchmark did not cover the four classes")
    if result.get("peak_tree_rss_gb", 99) > 0.9 * float(receipt.get("max_rss_gb", 6.0)):
        problems.append(
            f"peak memory {result.get('peak_tree_rss_gb')} GB is within 10 % of the {receipt.get('max_rss_gb', 6.0)} GB limit"
        )
    if not problems:
        total = full_run_estimate(result, train_list, valid, int(receipt.get("epochs", 30)))["hours_total"]
        if total > float(receipt.get("max_hours") or 0):
            problems.append(
                f"estimated {total} h exceeds max_hours {receipt.get('max_hours')}: raise it in the signed receipt"
            )
    return problems


# ---- budget, resume, environment ----------------------------------------------------------------------------------
def ledger_used(ledger: dict) -> float:
    return sum(float(seg["seconds"]) for seg in ledger.get("segments", []))


def remaining_seconds(ledger: dict, budget: float) -> float:
    return max(0.0, budget - ledger_used(ledger))


def fingerprint(plan: dict, receipt_sha: str, versions: dict) -> dict:
    import hashlib  # noqa: PLC0415

    listed = (Path(plan["work_dir"]) / "train_balanced.txt").read_bytes()
    keys = ("imgsz", "batch", "workers", "seed", "device")
    return {
        "train_list_sha256": hashlib.sha256(listed).hexdigest(), "receipt_sha256": receipt_sha,
        "args": {k: plan["train_args"][k] for k in keys}, "versions": versions,
    }  # fmt: skip


def resume_problems(saved: dict, current: dict, checkpoint_args: dict | None = None) -> list[str]:
    """A resume must continue the same run: same list, receipt, shape arguments, library versions and checkpoint."""
    keys = ("train_list_sha256", "receipt_sha256", "args", "versions")
    problems = [f"{k} differs from the run being resumed" for k in keys if saved.get(k) != current.get(k)]
    for key in ("imgsz", "batch", "seed"):
        if checkpoint_args and checkpoint_args.get(key) != current["args"].get(key):
            wrote = checkpoint_args.get(key)
            problems.append(f"the checkpoint was written with {key}={wrote}, the plan says {current['args'][key]}")
    return problems


def env_problems(lock_text: str, installed: dict[str, str]) -> list[str]:
    """Differences between the frozen lock (`name==version` lines) and the installed packages."""
    problems = []
    for line in lock_text.splitlines():
        if "==" in line and not line.startswith("#"):
            name, _, version = line.strip().partition("==")
            have = installed.get(name.lower().replace("_", "-"))
            if have != version:
                problems.append(f"{name}: lock {version}, installed {have}")
    return problems


def installed_versions() -> dict[str, str]:
    from importlib import metadata  # noqa: PLC0415

    return {d.metadata["Name"].lower().replace("_", "-"): d.version for d in metadata.distributions()}


def mlflow_locations(base: Path) -> dict:
    """MLflow 3 no longer accepts a plain file store: a local SQLite database plus an artifact folder."""
    base.mkdir(parents=True, exist_ok=True)
    return {"tracking_uri": f"sqlite:///{(base / 'mlflow.db').resolve().as_posix()}",
            "artifact_root": (base / "artifacts").resolve().as_uri()}  # fmt: skip


def prepare_experiment(locations: dict, name: str) -> str:
    """Create the experiment with an artifact folder inside the run area (the default would be ./mlruns)."""
    import mlflow  # noqa: PLC0415

    mlflow.set_tracking_uri(locations["tracking_uri"])
    existing = mlflow.get_experiment_by_name(name)
    return (
        existing.experiment_id
        if existing
        else mlflow.create_experiment(name, artifact_location=locations["artifact_root"])
    )


def selftest_mlflow(out: Path) -> dict:
    """Log a run into the local store and read it back; proves the tracking path without any training."""
    import mlflow  # noqa: PLC0415
    from mlflow import MlflowClient  # noqa: PLC0415

    locations = mlflow_locations(out)
    experiment = prepare_experiment(locations, "l15c2-selftest")
    with mlflow.start_run(experiment_id=experiment, run_name="selftest") as run:
        mlflow.log_param("imgsz", 416)
        mlflow.log_metric("metrics/mAP50B", 0.5, step=1)  # Ultralytics strips the brackets: MLflow 3 rejects them
        (out / "note.txt").write_text("selftest", encoding="utf-8")
        mlflow.log_artifact(str(out / "note.txt"))
    client = MlflowClient(tracking_uri=locations["tracking_uri"])
    data = client.get_run(run.info.run_id)
    return {"store": locations["tracking_uri"], "param_imgsz": data.data.params["imgsz"],
            "metric": data.data.metrics["metrics/mAP50B"], "mlflow": mlflow.__version__,
            "artifacts": [f.path for f in client.list_artifacts(run.info.run_id)],
            "artifact_location": client.get_experiment(experiment).artifact_location}  # fmt: skip


# ---- execution ----------------------------------------------------------------------------------------------------
def tree_rss_gb() -> float:
    """Memory of this process and all its children (the data-loader workers), in GB."""
    import psutil  # noqa: PLC0415

    me = psutil.Process()
    total = me.memory_info().rss
    for child in me.children(recursive=True):
        try:
            total += child.memory_info().rss
        except psutil.Error:
            continue
    return total / 1024**3


def execute(plan: dict, receipt: dict, benchmark: bool) -> dict:
    import hashlib  # noqa: PLC0415

    try:
        import torch  # noqa: PLC0415
        import ultralytics  # noqa: PLC0415
        from ultralytics import YOLO, settings  # noqa: PLC0415
    except ImportError as error:
        raise SystemExit(f"refused: {error}; the environment is `.venv-train` (see requirements-train.lock)") from None
    work = Path(plan["work_dir"])
    ledger_file, finger_file = work / "budget_ledger.json", work / "run_fingerprint.json"
    ledger = json.loads(ledger_file.read_text()) if ledger_file.is_file() else {"segments": []}
    budget = plan["budget_seconds"]
    if budget and remaining_seconds(ledger, budget) <= 0:
        raise SystemExit("refused: the time budget is spent; raise max_hours in the signed receipt to continue")
    versions = {"torch": torch.__version__, "ultralytics": ultralytics.__version__}
    digest = hashlib.sha256(json.dumps(receipt, sort_keys=True).encode()).hexdigest()
    now = fingerprint(plan, digest, versions)
    args = dict(plan["train_args"])
    if plan["resume"]:
        saved = json.loads(finger_file.read_text()) if finger_file.is_file() else {}
        checkpoint = torch.load(plan["weights"], map_location="cpu", weights_only=False)
        problems = resume_problems(saved, now, checkpoint.get("train_args"))
        if problems:
            raise SystemExit("refused: cannot resume: " + "; ".join(problems))
        args = {"resume": True}
    else:
        finger_file.write_text(json.dumps(now, indent=1))
    prepare_experiment(plan["mlflow"], plan["mlflow"]["experiment"])
    os.environ["MLFLOW_TRACKING_URI"] = plan["mlflow"]["tracking_uri"]
    os.environ["MLFLOW_EXPERIMENT_NAME"] = plan["mlflow"]["experiment"]
    settings.update({"mlflow": True})
    torch.set_num_threads(max(1, (os.cpu_count() or 4) - 2))
    timing = {"train_s": 0.0, "val_s": 0.0, "epochs": []}
    mark, peak, stop = {}, {"gb": 0.0}, threading.Event()
    segment = {"started": time.time(), "seconds": 0.0}
    ledger["segments"].append(segment)

    held = {"trainer": None, "stopped_because": None}

    def watch():
        while not stop.is_set():
            rss = tree_rss_gb()
            peak["gb"] = max(peak["gb"], rss)
            segment["seconds"] = time.time() - segment["started"]
            reason = guard_reason(
                ledger_used(ledger), budget, memory_gb()[1], rss, plan["min_free_gb"], plan["max_rss_gb"]
            )
            if reason and held["trainer"] is not None and not held["stopped_because"]:
                held["stopped_because"] = reason
                held["trainer"].stop = True  # checked after every batch: the run ends within seconds, mid-epoch
            time.sleep(2)

    def begin(name):
        return lambda trainer: mark.__setitem__(name, time.time())

    def end(name, key):
        def inner(trainer):
            timing[key] += time.time() - mark.get(name, time.time())

        return inner

    def epoch_end(trainer):
        segment["seconds"] = time.time() - segment["started"]
        ledger_file.write_text(json.dumps(ledger, indent=1))
        timing["epochs"].append(
            {"epoch": trainer.epoch + 1, "train_s": round(timing["train_s"], 1), "val_s": round(timing["val_s"], 1)}
        )
        if budget and remaining_seconds(ledger, budget) <= 0:
            trainer.stop = True  # the receipt's time budget, counted across resumes

    model = YOLO(plan["weights"])
    events = (
        ("on_train_start", lambda trainer: held.__setitem__("trainer", trainer)),
        ("on_train_epoch_start", begin("t")), ("on_train_epoch_end", end("t", "train_s")),
        ("on_val_start", begin("v")), ("on_val_end", end("v", "val_s")), ("on_fit_epoch_end", epoch_end),
    )  # fmt: skip
    for event, fn in events:
        model.add_callback(event, fn)
    threading.Thread(target=watch, daemon=True).start()
    try:
        model.train(**args)
    finally:
        stop.set()
        segment["seconds"] = time.time() - segment["started"]
        ledger_file.write_text(json.dumps(ledger, indent=1))
    result = {
        "seconds_total": round(segment["seconds"], 1), "train_seconds": round(timing["train_s"], 1),
        "val_seconds": round(timing["val_s"], 1), "peak_tree_rss_gb": round(peak["gb"], 2),
        "train_list": plan["train_list"], "valid_images": plan["valid_images"], "benchmark": benchmark,
        "classes_in_train_list": plan["classes_in_train_list"], "stopped_because": held["stopped_because"], "budget_used_s": round(ledger_used(ledger), 1),
        "torch": torch.__version__, "xpu_available": bool(getattr(torch, "xpu", None) and torch.xpu.is_available()),
    }  # fmt: skip
    name = "benchmark_result.json" if benchmark else "run_result.json"
    (work / name).write_text(json.dumps(result, indent=1))
    return result


def export_openvino(run: Path, int8: bool = False, imgsz: int = 416, bundle_dir: Path | None = None) -> dict:
    from ultralytics import YOLO  # noqa: PLC0415

    best = run / "weights" / "best.pt"
    if not best.is_file():
        raise SystemExit(f"refused: {best} does not exist: train first")
    kwargs = {"format": "openvino", "imgsz": imgsz, "half": False}
    if int8:
        problems = ["--bundle-dir needed"]
        if bundle_dir:
            problems = calibration_problems(run.parent / "calibration_train.txt", run.parent / "dataset")
        if problems:
            raise SystemExit("refused: INT8 calibration: " + "; ".join(problems))
        kwargs |= {"int8": True, "data": str(run.parent / "calibration.yaml")}
    exported = str(YOLO(str(best)).export(**kwargs))
    return {"exported": exported, "int8": int8, "calibration": "train only" if int8 else None}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("resources")
    d = sub.add_parser("draft-receipt")
    d.add_argument("--draft", type=Path, required=True)
    d.add_argument("--out", type=Path, required=True)
    e = sub.add_parser("estimate")
    e.add_argument("--seconds", type=float, required=True)
    e.add_argument("--images", type=int, required=True)
    e.add_argument("--epochs", type=int, default=30)
    for name in ("plan", "benchmark", "train"):
        t = sub.add_parser(name)
        t.add_argument("--receipt", type=Path, required=True)
        t.add_argument("--bundle-zip", type=Path, required=True)
        t.add_argument("--bundle-dir", type=Path, required=True)
        t.add_argument("--out", type=Path, default=Path("runs"))
        t.add_argument("--spot-report", type=Path)
        t.add_argument("--execute", action="store_true")
    sub.add_parser("selftest-mlflow").add_argument("--out", type=Path, required=True)
    c = sub.add_parser("env-check")
    c.add_argument("--lock", type=Path, required=True)
    x = sub.add_parser("export-openvino")
    x.add_argument("--run", type=Path, required=True)
    x.add_argument("--bundle-dir", type=Path)
    x.add_argument("--int8", action="store_true")
    args = parser.parse_args()
    if args.command == "resources":
        print(json.dumps(collect_resources(), indent=1))
        return 0
    if args.command == "draft-receipt":
        args.out.write_text(
            json.dumps(local_receipt(json.loads(args.draft.read_text(encoding="utf-8"))), indent=1) + "\n"
        )
        return 0
    if args.command == "estimate":
        print(json.dumps(estimate(args.seconds, args.images, epochs=args.epochs), indent=1))
        return 0
    if args.command == "selftest-mlflow":
        args.out.mkdir(parents=True, exist_ok=True)
        print(json.dumps(selftest_mlflow(args.out), indent=1))
        return 0
    if args.command == "env-check":
        problems = env_problems(args.lock.read_text(encoding="utf-8"), installed_versions())
        print(json.dumps({"differences": problems, "ok": not problems}, indent=1))
        return 0 if not problems else 1
    if args.command == "export-openvino":
        print(json.dumps(export_openvino(args.run, args.int8, bundle_dir=args.bundle_dir)))
        return 0
    receipt = json.loads(args.receipt.read_text(encoding="utf-8"))
    check = pf.preflight(args.bundle_zip, args.receipt, spot_report=args.spot_report, local=True)
    plan = train_plan(receipt, args.bundle_dir, args.out, benchmark=args.command == "benchmark")
    resources = collect_resources()
    mismatch = verify_dir_matches_zip(args.bundle_zip, args.bundle_dir)
    gate = []
    if args.command == "train":
        done = args.out / "l15c2" / "benchmark" / "benchmark_result.json"
        gate = benchmark_problems(
            json.loads(done.read_text()) if done.is_file() else None, receipt, plan["train_list"], 496
        )
    refusal = (
        check["blocking"]
        + check["pending"]
        + [f"unpacked folder is not the qualified ZIP: {m}" for m in mismatch]
        + [f"benchmark gate: {g}" for g in gate]
        + ([] if resources["enough_for_training"] else ["not enough free RAM"])
    )
    print(json.dumps({"plan": plan, "resources": resources, "would_refuse": refusal}, indent=1))
    if not args.execute:
        return 0
    if refusal:
        print("refused: " + "; ".join(refusal), file=sys.stderr)
        return 2
    print(json.dumps(execute(plan, receipt, args.command == "benchmark"), indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
