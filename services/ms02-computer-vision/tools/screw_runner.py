# ruff: noqa: E501
"""L15C.3B - automated, resumable runner of the pre-registered Screw experiments (host side, `.venv-train`).

  .venv-train/Scripts/python.exe services/ms02-computer-vision/tools/screw_runner.py --execute

Preflight (refuses otherwise): >= 8 GB free RAM, disk, Docker, the plan and split hashes equal the pre-registered ones, weights hashes,
no confirm result yet. Runs E1, E2a, E2b, E3, E4 (then E5 by the pre-registered rule), one container at a time (offline, 4 CPU, 7 GB),
with a 3 600 s timeout each and a 14 400 s total budget, a resource monitor, MLflow tracking after every experiment, a resumable ledger,
then the selection rule on DEV and - only if a candidate beats the frozen reference - ONE confirm evaluation with the frozen threshold.
Nothing is promoted, nothing is deployed, the frozen models are never touched.

Units: every memory threshold is in GiB (2**30 bytes) of psutil `available` memory (free + reclaimable cache), the figure the preflight
and the 1 GiB kill guard share; Task Manager's "free" memory is smaller. Single instance (runner.lock), exit codes: 0 complete,
2 preflight refused, 3 incomplete (an experiment waited for RAM in vain: run again), 4 another instance is running.
Before every experiment the free RAM must stay >= the floor for RAM_HOLD_S consecutive seconds. A started confirm look is final
(selection_lock.json): it is never repeated, whatever happens to it.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd
import psutil

REPO = Path(__file__).resolve().parents[3]
EV = REPO / "evidence" / "l15c3b"
PLAN = REPO / "experiments/l15c3/screw_remediation.json"
SPLIT = REPO / "experiments/l15c3/screw_dev_confirm_split.json"
PREREG_PLAN_SHA = "8eaa8c65dabf75f46a4354f662ac05e2f54f0e94e1555a9fff2a5941a3d802b7"
PREREG_SPLIT_SHA = "bf2e2a96a95e9baa49bdb46d640f4077e2ccccf0b4eb6d2fbccd2a6c41c3a9bb"
MIN_FREE_RAM_GB = 8.0  # default floor; lowered only by an explicit, ledger-recorded --min-free-ram-gb
TOTAL_BUDGET_S = 14_400
TIMEOUT_S = 3_600
RAM_HOLD_S = 60  # the floor must hold this long before each experiment
RAM_WAIT_MAX_S = 900  # give up waiting (experiment skipped, rerun later) after this long
LOCK = EV / "runner.lock"
ORDER = ["E1", "E2a", "E2b", "E3", "E4"]
FROZEN_THRESHOLD = 2.042280912399292  # L07/L08 val_q95 of the frozen Screw PatchCore
IMAGE = "vq360-ms02:net8"

spec = importlib.util.spec_from_file_location("screw_experiments", Path(__file__).with_name("screw_experiments.py"))
se = importlib.util.module_from_spec(spec)
sys.modules["screw_experiments"] = se
spec.loader.exec_module(se)


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def free_ram_gb() -> float:
    return psutil.virtual_memory().available / 2**30


def wait_ram_sustained(floor: float, hold: int = RAM_HOLD_S, max_wait: int = RAM_WAIT_MAX_S) -> bool:
    """True once available RAM stayed >= floor for `hold` consecutive seconds (polled every 5 s); False after `max_wait`."""
    since, started = None, time.monotonic()
    while time.monotonic() - started <= max_wait:
        if free_ram_gb() >= floor:
            since = since if since is not None else time.monotonic()
            if time.monotonic() - since >= hold:
                return True
        else:
            since = None
        time.sleep(5)
    return False


def acquire_lock() -> bool:
    """Single instance: refuse when a live screw_runner process already holds runner.lock; take over a stale lock."""
    EV.mkdir(parents=True, exist_ok=True)
    if LOCK.exists():
        try:
            held = json.loads(LOCK.read_text(encoding="utf-8"))
            proc = psutil.Process(held["pid"])
            if proc.is_running() and "screw_runner" in " ".join(proc.cmdline()) and held["pid"] != __import__("os").getpid():
                return False
        except (psutil.Error, ValueError, KeyError, OSError):
            pass
    LOCK.write_text(json.dumps({"pid": __import__("os").getpid(), "since": now()}), encoding="utf-8")
    return True


def release_lock() -> None:
    try:
        if json.loads(LOCK.read_text(encoding="utf-8")).get("pid") == __import__("os").getpid():
            LOCK.unlink()
    except (OSError, ValueError):
        pass


def preflight() -> list[str]:
    problems = []
    if sha(PLAN) != PREREG_PLAN_SHA:
        problems.append("the plan differs from the pre-registered one")
    if sha(SPLIT) != PREREG_SPLIT_SHA:
        problems.append("the dev/confirm split differs from the pre-registered one")
    if free_ram_gb() < MIN_FREE_RAM_GB:
        problems.append(f"only {free_ram_gb():.1f} GB of RAM free, {MIN_FREE_RAM_GB:.0f} GB required (close Chrome or other programs)")
    if psutil.disk_usage(str(REPO)).free / 2**30 < 8:
        problems.append("less than 8 GB of disk free")
    wp = json.loads((REPO / "evidence/ms02-l15c3b/weights/wide_resnet50_2.provenance.json").read_text())
    if sha(REPO / "evidence/ms02-l15c3b/weights/wide_resnet50_2-95faca4d.pth") != wp["sha256"] or not wp["sha256"].startswith("95faca4d"):
        problems.append("wide_resnet50_2 weights failed their integrity check")
    if sha(REPO / "evidence/ms04-l07/weights/resnet18-f37072fd.pth") != "f37072fd47e89c5e827621c5baffa7500819f7896bbacec160b1a16c560e07ec":
        problems.append("resnet18 weights failed their integrity check")
    if subprocess.run(["docker", "info"], capture_output=True).returncode:
        problems.append("Docker is not available")
    if (EV / "confirm").exists():
        problems.append("a confirm evaluation already exists: the single look is spent")
    return problems


def load_ledger() -> dict:
    path = EV / "ledger.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {"plan_sha256": PREREG_PLAN_SHA, "split_sha256": PREREG_SPLIT_SHA, "created": now(), "budget_s": TOTAL_BUDGET_S, "spent_s": 0.0, "experiments": {}, "events": []}


def save_ledger(ledger: dict) -> None:
    (EV / "ledger.json").write_text(json.dumps(ledger, indent=1), encoding="utf-8")


def docker_run(args: list[str], name: str, monitor_csv: Path, timeout: int, interval: float = 20) -> tuple[int, float]:
    cmd = ["docker", "run", "--rm", "--name", name, "--user", "0", "--network", "none", "--cpus", "4", "-m", "7g", "--memory-swap", "7g", "--entrypoint", "python",
           "-v", f"{REPO.as_posix()}:/repo:ro", "-v", f"{EV.as_posix()}:/out", "-e", "PYTHONDONTWRITEBYTECODE=1", "-e", "PYTHONPATH=/opt/ms02-deps", IMAGE, *args]
    stop = threading.Event()

    def watch() -> None:
        with monitor_csv.open("w", encoding="utf-8") as f:
            f.write("utc,host_free_gb,container_mem_mib,container_cpu_pct\n")
            while not stop.wait(interval):
                stats = subprocess.run(["docker", "stats", "--no-stream", "--format", "{{.MemUsage}}|{{.CPUPerc}}", name], capture_output=True, text=True).stdout.strip()
                mem, _, cpu = stats.partition("|")
                f.write(f"{now()},{free_ram_gb():.2f},{mem.split('/')[0].strip()},{cpu}\n")
                f.flush()
                if free_ram_gb() < 1.0:  # the host is about to swap: stop rather than freeze the workstation
                    subprocess.run(["docker", "kill", name], capture_output=True)

    thread = threading.Thread(target=watch, daemon=True)
    thread.start()
    started = time.perf_counter()
    try:
        proc = subprocess.run(cmd, env={**__import__("os").environ, "MSYS_NO_PATHCONV": "1"}, timeout=timeout, capture_output=True, text=True, encoding="utf-8", errors="replace")
        rc = proc.returncode
        (monitor_csv.with_suffix(".log")).write_text((proc.stdout or "")[-4000:] + "\n---\n" + (proc.stderr or "")[-4000:], encoding="utf-8")
    except subprocess.TimeoutExpired:
        subprocess.run(["docker", "kill", name], capture_output=True)
        rc = 124
    finally:
        stop.set()
        thread.join(timeout=30)
    return rc, time.perf_counter() - started


def mlflow_log(exp_id: str, result: dict, cohort: str, extra_tags: dict | None = None) -> str:
    import mlflow

    mlflow.set_tracking_uri("sqlite:///" + (REPO / "runs/l15c2/mlflow/mlflow.db").resolve().as_posix())
    mlflow.set_experiment("l15c3-screw-remediation")
    metrics = result.get(f"{cohort}_metrics", {})
    with mlflow.start_run(run_name=f"{exp_id}-{cohort}") as run:
        mlflow.set_tags({"stage": "exploratory", "cohort": cohort, "promotion": "none", "qualification": "false", "plan_sha256": PREREG_PLAN_SHA, "split_sha256": PREREG_SPLIT_SHA, "experiment": exp_id, **(extra_tags or {})})
        mlflow.log_params({k: str(v) for k, v in result.get("parameters", {}).items()})
        mlflow.log_params({"weights_sha256": result.get("weights_sha256", ""), "model_sha256": result.get("model_sha256", ""), "seed": result.get("seed", "")})
        for key in ("fit_seconds", "load_seconds", "peak_rss_mib", "train_images_fitted", "test_images_read", "confirm_ids_read", "model_bytes", "validation_false_alerts_val_q95"):
            if key in result:
                mlflow.log_metric(key, float(result[key]))
        for key, value in result.get("latency_ms", {}).items():
            mlflow.log_metric(f"latency_{key}_ms", value)
        if metrics:
            mlflow.log_metric("auroc", metrics["auroc"])
            for name, op in metrics["policies"].items():
                mlflow.log_metrics({f"{name}/recall": op["recall"], f"{name}/fpr": op["fpr"] or 0.0, f"{name}/tp": op["tp"], f"{name}/fn": op["fn"], f"{name}/fp": op["fp"]})
            for t, v in metrics["by_defect_type"].items():
                mlflow.log_metrics({f"type/{t}/recall": v["recall"], f"type/{t}/auroc": v["auroc_vs_good"]})
            for t, v in metrics["by_area_tertile"].items():
                mlflow.log_metrics({f"area/{t}/recall": v["recall"], f"area/{t}/auroc": v["auroc_vs_good"]})
        out = EV / exp_id
        for name in ("result.json", "confirm_result.json", "resources.csv", "resources.log"):
            if (out / name).exists():
                mlflow.log_artifact(str(out / name), exp_id)
        return run.info.run_id


def reference_dev_and_confirm() -> dict:
    """E0: the frozen L08 PatchCore, replayed from saved scores (no inference) on dev and on confirm."""
    split = json.loads(SPLIT.read_text(encoding="utf-8"))
    gold = next((REPO / "evidence/ms03-l06/gold/mvtec_ad-screw").iterdir())
    meta = pd.read_parquet(gold / "test-official.parquet")[["image_id", "label", "defect_type", "defect_area_ratio"]]
    preds = json.loads((REPO / "evidence/ms04-l08/runs/screw/patchcore/predictions.json").read_text(encoding="utf-8-sig"))
    scores = {p["image_id"]: p["score"] for p in preds}
    out = {}
    for part in ("dev", "confirm"):
        sub = meta[meta.image_id.isin(set(split[part]))].sort_values("image_id")
        s = {i: scores[i] for i in sub.image_id}
        pol = {"val_q95": FROZEN_THRESHOLD, "val_q99": float("nan"), "norm_q90": float("nan")}
        m = se.metrics_for(s, sub, {"val_q95": FROZEN_THRESHOLD, "val_q99": FROZEN_THRESHOLD, "norm_q90": FROZEN_THRESHOLD})
        m["policies"] = {"val_q95": m["policies"]["val_q95"]}
        out[part] = {"metrics": m, "scores": s}
        del pol
    return out


def qualifies(result: dict, e0_auroc: float, margin: float) -> bool:
    return result["dev_metrics"]["auroc"] - e0_auroc >= margin


def drop_reason(result: dict, plan: dict) -> str | None:
    rules = plan["drop_rules"]
    if result["latency_ms"]["p95"] > rules["p95_latency_ms_gt"]:
        return "p95 latency above 2000 ms"
    if result["peak_rss_mib"] > rules["peak_rss_gb_gt"] * 1024:
        return "peak RSS above 8 GB"
    if result["fit_seconds"] > rules["fit_seconds_gt"]:
        return "fit time above 3600 s"
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--execute", action="store_true")
    ap.add_argument("--min-free-ram-gb", type=float, default=8.0, help="owner-approved exception for one series; recorded in the ledger")
    a = ap.parse_args()
    global MIN_FREE_RAM_GB
    MIN_FREE_RAM_GB = a.min_free_ram_gb
    if (EV / "COMPLETE.json").exists():
        print(json.dumps({"complete": json.loads((EV / "COMPLETE.json").read_text(encoding="utf-8"))}))
        return 0
    problems = preflight()
    print(json.dumps({"preflight_problems": problems, "free_ram_gb": round(free_ram_gb(), 2)}))
    if problems or not a.execute:
        return 2 if problems else 0
    if not acquire_lock():
        print(json.dumps({"refused": "another screw_runner instance is running"}))
        return 4
    import atexit

    atexit.register(release_lock)
    plan = json.loads(PLAN.read_text(encoding="utf-8"))
    ledger = load_ledger()
    ledger["events"].append({"at": now(), "event": "ram_floor", "min_free_ram_gb": MIN_FREE_RAM_GB, "default": 8.0, "note": "owner-approved exception for this series" if MIN_FREE_RAM_GB < 8.0 else "default"})
    ref = reference_dev_and_confirm()
    e0 = ref["dev"]["metrics"]
    (EV / "E0_reference_replay.json").write_text(json.dumps({"dev": e0, "confirm_metrics_not_used_for_selection": ref["confirm"]["metrics"]}, indent=1), encoding="utf-8")
    ledger["events"].append({"at": now(), "event": "E0 replay done", "dev_auroc": e0["auroc"]})

    def run_experiment(exp_id: str, extra: list[str] | None = None) -> None:
        status = ledger["experiments"].get(exp_id, {}).get("status", "")
        if status == "ok" or status.startswith(("failed", "INVALID", "skipped_budget")):
            return  # final outcomes are never replayed (budget); only skipped_low_ram is retried
        if ledger["spent_s"] >= TOTAL_BUDGET_S:
            ledger["experiments"][exp_id] = {"status": "skipped_budget"}
            return
        if not wait_ram_sustained(MIN_FREE_RAM_GB):
            ledger["experiments"][exp_id] = {"status": "skipped_low_ram", "free_ram_gb": round(free_ram_gb(), 2), "at": now()}
            save_ledger(ledger)
            return
        ledger["events"].append({"at": now(), "event": f"{exp_id} start", "free_ram_gb": round(free_ram_gb(), 2), "ram_held_s": RAM_HOLD_S})
        save_ledger(ledger)
        out = EV / exp_id
        out.mkdir(parents=True, exist_ok=True)
        rc, seconds = docker_run(["/repo/services/ms02-computer-vision/tools/screw_experiments.py", "--experiment", exp_id, "--out", f"/out/{exp_id}", *(extra or [])],
                                 f"l15c3b-{exp_id.lower()}", out / "resources.csv", min(TIMEOUT_S, int(TOTAL_BUDGET_S - ledger["spent_s"])))
        ledger["spent_s"] += seconds
        entry = {"status": "ok" if rc == 0 and (out / "result.json").exists() else f"failed_rc_{rc}", "seconds": round(seconds, 1), "finished": now()}
        if entry["status"] == "ok":
            result = json.loads((out / "result.json").read_text(encoding="utf-8"))
            entry["dev_auroc"] = result["dev_metrics"]["auroc"]
            entry["drop_reason"] = drop_reason(result, plan)
            entry["confirm_ids_read"] = result["confirm_ids_read"]
            if result["confirm_ids_read"] != 0:
                entry["status"] = "INVALID_confirm_read"
            entry["mlflow_run_id"] = mlflow_log(exp_id, result, "dev")
        ledger["experiments"][exp_id] = entry
        ledger["events"].append({"at": now(), "event": f"{exp_id} {entry['status']}", "seconds": entry["seconds"]})
        save_ledger(ledger)
        print(json.dumps({exp_id: entry}), flush=True)

    def waiting() -> list[str]:
        return [e for e, v in ledger["experiments"].items() if v.get("status") == "skipped_low_ram"]

    for exp_id in ORDER:
        run_experiment(exp_id)
    if waiting():
        save_ledger(ledger)
        print(json.dumps({"incomplete": waiting()}), flush=True)
        return 3

    # E5: the pre-registered combination rule
    ok = {e: json.loads((EV / e / "result.json").read_text(encoding="utf-8")) for e in ORDER if ledger["experiments"].get(e, {}).get("status") == "ok" and not ledger["experiments"][e].get("drop_reason")}
    good = {e: r for e, r in ok.items() if qualifies(r, e0["auroc"], 0.02)}
    if good and ledger["experiments"].get("E5", {}).get("status") in (None, "skipped_low_ram"):
        params = {"augment": "rot4" if "E1" in good else "none", "size": 256, "backbone": "resnet18", "layers": ["layer2", "layer3"], "coreset_sampling_ratio": 0.05 if "E3" in good else 0.005, "neighbors": 1}
        sizes = {e: r for e, r in good.items() if e in ("E2a", "E2b")}
        if sizes:
            params["size"] = int(max(sizes.values(), key=lambda r: r["dev_metrics"]["auroc"])["parameters"]["size"])
        if "E4" in good:
            params |= {"backbone": "wide_resnet50_2", "weights": "wide_resnet50_2-95faca4d.pth"}
        params["composed_from"] = sorted(good)
        (EV / "E5").mkdir(exist_ok=True)
        (EV / "E5" / "params.json").write_text(json.dumps(params, indent=1), encoding="utf-8")
        run_experiment("E5", ["--params-json", "/out/E5/params.json"])
        if waiting():
            save_ledger(ledger)
            print(json.dumps({"incomplete": waiting()}), flush=True)
            return 3
    elif not good and "E5" not in ledger["experiments"]:
        ledger["experiments"]["E5"] = {"status": "skipped_by_rule", "reason": "no experiment gained >= 0.02 dev AUROC over E0"}
        ledger["events"].append({"at": now(), "event": "E5 skipped: bottleneck not the model factors tried (acquisition)"})
    save_ledger(ledger)

    # selection (dev only, pre-registered rule)
    ok = {e: json.loads((EV / e / "result.json").read_text(encoding="utf-8")) for e in [*ORDER, "E5"] if ledger["experiments"].get(e, {}).get("status") == "ok" and not ledger["experiments"][e].get("drop_reason")}
    rows = []
    for e, r in ok.items():
        op = r["dev_metrics"]["policies"]["val_q95"]
        if op["fpr"] is not None and op["fpr"] <= 0.10:
            rows.append((op["recall"], r["dev_metrics"]["auroc"], -r["latency_ms"]["p95"], e))
    rows.sort(reverse=True)
    e0op = e0["policies"]["val_q95"]
    selection = {"made_at": now(), "reference_dev": {"recall": e0op["recall"], "auroc": e0["auroc"], "fpr": e0op["fpr"]}, "ranking": [{"experiment": e, "dev_recall": rec, "dev_auroc": au, "p95_ms": -neg} for rec, au, neg, e in rows]}
    best = rows[0][3] if rows else None
    improves = best is not None and (rows[0][0] > e0op["recall"] and rows[0][1] > e0["auroc"])
    selection["candidate"] = best if improves else None
    selection["decision"] = f"{best} selected for the single confirm look" if improves else "no candidate beats the frozen reference on dev recall AND AUROC: no confirm evaluation, the reference stays"
    if (EV / "selection.json").exists():  # the selection is made once, from the same ledger: never rewritten
        selection = json.loads((EV / "selection.json").read_text(encoding="utf-8"))
        best = selection["candidate"] or best
        improves = selection["candidate"] is not None
    else:
        (EV / "selection.json").write_text(json.dumps(selection, indent=1), encoding="utf-8")
        ledger["events"].append({"at": now(), "event": "selection", "decision": selection["decision"]})
        save_ledger(ledger)
    print(json.dumps(selection), flush=True)
    if not improves:
        (EV / "COMPLETE.json").write_text(json.dumps({"at": now(), "confirm": "not run: no candidate", "spent_s": round(ledger["spent_s"], 1)}), encoding="utf-8")
        return 0
    if (EV / "selection_lock.json").exists():  # a confirm look was already started: it is final, whatever its outcome
        ledger["events"].append({"at": now(), "event": "confirm not repeated (lock exists)"})
        save_ledger(ledger)
        (EV / "COMPLETE.json").write_text(json.dumps({"at": now(), "confirm": "single look already spent", "spent_s": round(ledger["spent_s"], 1)}), encoding="utf-8")
        return 0

    result = ok[best]
    lock = {"candidate": best, "locked_at": now(), "threshold": result["policies"]["val_q95"], "val_q99": result["policies"]["val_q99"], "norm_q90": result["policies"]["norm_q90"], "model_sha256": result["model_sha256"], "plan_sha256": PREREG_PLAN_SHA,
            "selection_sha256": sha(EV / "selection.json"), "rule": "threshold frozen from validation normals (val_q95); no recalibration on confirm"}
    (EV / "selection_lock.json").write_text(json.dumps(lock, indent=1), encoding="utf-8")
    if not wait_ram_sustained(MIN_FREE_RAM_GB):
        (EV / "selection_lock.json").unlink()  # nothing was read yet: the look is not spent, retry on the next pass
        print(json.dumps({"incomplete": ["confirm waiting for RAM"]}), flush=True)
        return 3
    ledger["confirm"] = {"candidate": best, "status": "started", "at": now()}
    save_ledger(ledger)
    rc, seconds = docker_run(["/repo/services/ms02-computer-vision/tools/screw_experiments.py", "--experiment", best, "--out", f"/out/{best}", "--phase", "confirm", "--lock", "/out/selection_lock.json"],
                             "l15c3b-confirm", EV / best / "resources_confirm.csv", 1800)
    ledger["spent_s"] += seconds
    cres = EV / best / "confirm_result.json"
    if rc == 0 and cres.exists():
        (EV / "confirm").mkdir(exist_ok=True)
        confirm = json.loads(cres.read_text(encoding="utf-8"))
        ledger["confirm"] = {"candidate": best, "mlflow_run_id": mlflow_log(best, confirm, "confirm", {"cohort_note": "single pre-registered look, exploratory"}), "auroc": confirm["confirm_metrics"]["auroc"]}
        (EV / "confirm" / "done.json").write_text(json.dumps({"at": now(), "candidate": best}), encoding="utf-8")
    else:
        ledger["confirm"] = {"candidate": best, "status": f"failed_rc_{rc}"}
    save_ledger(ledger)
    (EV / "COMPLETE.json").write_text(json.dumps({"at": now(), "confirm": ledger["confirm"].get("status", "done"), "spent_s": round(ledger["spent_s"], 1)}), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
