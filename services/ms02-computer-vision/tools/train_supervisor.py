# ruff: noqa: E501
"""Supervise `local_train.py train`: resources, status, checkpoint backups, automatic resume, MLflow.

  train_supervisor.py --receipt R --bundle-zip Z --bundle-dir D --spot-report S [--out runs] [--poll 60] [--max-restarts 5]

It only re-runs the same `local_train.py train --execute` command (which refuses unless its own preflight is ready and
resumes from last.pt by itself), so every gate of local_train stays in force. Per poll: free RAM, the process-tree RSS,
epochs done from results.csv, written to `supervisor/status.json` and `supervisor/resources.csv` under the work folder;
last.pt and best.pt are copied with their SHA-256 when they change (`supervisor/checkpoints/`). Restart policy:
exit 0 with a result file and no stop reason = done; a stop because of low RAM waits until RAM is back, then resumes;
a spent time budget, a refusal (exit 2) or too many crashes ends the supervision. At the end the resource series, the
status and the checkpoint manifest are logged to the run in MLflow."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import local_train as lt  # noqa: E402


def epochs_done(results_csv: Path) -> tuple[int, dict]:
    """Number of finished epochs and the last row of Ultralytics' results.csv."""
    if not results_csv.is_file():
        return 0, {}
    rows = list(csv.DictReader(results_csv.read_text(encoding="utf-8").splitlines()))
    rows = [{k.strip(): v for k, v in r.items()} for r in rows]
    return len(rows), (rows[-1] if rows else {})


def next_action(returncode: int, result: dict | None, restarts: int, max_restarts: int, epochs: int, done: int) -> str:
    """`done`, `resume`, `wait_ram` or `stop:<why>` after a child ended."""
    if returncode == 2:
        return "stop:refused by the local preflight (exit 2)"
    if result is not None and returncode == 0:
        reason = str(result.get("stopped_because") or "")
        if not reason:
            return "done"
        if "free RAM" in reason:
            return "wait_ram" if restarts < max_restarts else "stop:too many restarts"
        return f"stop:{reason}"
    if done >= epochs:
        return "done"
    return "resume" if restarts < max_restarts else "stop:too many restarts"


def backup(source: Path, folder: Path, epoch: int) -> dict | None:
    if not source.is_file():
        return None
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    target = folder / f"{source.stem}-epoch{epoch:02d}-{digest[:12]}.pt"
    if not target.exists():
        folder.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
    return {"file": target.name, "sha256": digest, "epoch": epoch, "bytes": source.stat().st_size}


def log_to_mlflow(plan: dict, sup: Path, work: Path) -> dict:
    """Add the supervision data to the newest run of the training experiment (Ultralytics created it)."""
    try:
        import mlflow  # noqa: PLC0415

        mlflow.set_tracking_uri(plan["mlflow"]["tracking_uri"])
        client = mlflow.MlflowClient()
        experiment = client.get_experiment_by_name(plan["mlflow"]["experiment"])
        (run,) = client.search_runs([experiment.experiment_id], order_by=["attributes.start_time DESC"], max_results=1)
        rid = run.info.run_id
        with (sup / "resources.csv").open(encoding="utf-8") as handle:
            for step, row in enumerate(csv.DictReader(handle)):
                for key in ("free_ram_gb", "tree_rss_gb"):
                    client.log_metric(rid, f"resources/{key}", float(row[key]), step=step)
        for name in ("status.json", "checkpoints.json", "resources.csv"):
            if (sup / name).is_file():
                client.log_artifact(rid, str(sup / name), "supervisor")
        for name in ("run_result.json", "budget_ledger.json", "run_fingerprint.json", "train_balanced.txt"):
            if (work / name).is_file():
                client.log_artifact(rid, str(work / name), "training")
        return {"experiment_id": experiment.experiment_id, "run_id": rid}
    except Exception as error:  # noqa: BLE001 - supervision must not fail because of logging
        return {"error": f"{type(error).__name__}: {error}"[:200]}


def run(args: argparse.Namespace) -> int:
    import os  # noqa: PLC0415

    receipt = json.loads(args.receipt.read_text(encoding="utf-8"))
    plan = lt.train_plan(receipt, args.bundle_dir, args.out)
    work = Path(plan["work_dir"])
    sup = work / "supervisor"
    sup.mkdir(parents=True, exist_ok=True)
    epochs = plan["train_args"]["epochs"]
    command = [sys.executable, "-u", str(HERE / "local_train.py"), "train", "--receipt", str(args.receipt),
               "--bundle-zip", str(args.bundle_zip), "--bundle-dir", str(args.bundle_dir), "--out", str(args.out), "--execute"]  # fmt: skip
    if args.spot_report:
        command += ["--spot-report", str(args.spot_report)]
    manifest: dict[str, dict] = {}
    started, restarts = time.time(), 0
    status = {"state": "starting", "epochs": epochs, "restarts": 0}
    results = work / "run" / "results.csv"
    log = sup / "resources.csv"
    if not log.exists():
        log.write_text("utc,elapsed_s,free_ram_gb,tree_rss_gb,epochs_done\n", encoding="utf-8")
    while True:
        out = (sup / f"stdout-{restarts}.txt").open("w", encoding="utf-8", errors="replace")
        child = subprocess.Popen(
            command, stdout=out, stderr=subprocess.STDOUT, env={**os.environ, "PYTHONUNBUFFERED": "1"}
        )
        while child.poll() is None:
            done, last = epochs_done(results)
            free, rss = lt.memory_gb()[1], lt.tree_rss_gb()
            stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            with log.open("a", encoding="utf-8") as handle:
                handle.write(f"{stamp},{time.time() - started:.0f},{free:.2f},{rss:.2f},{done}\n")
            for name in ("last", "best"):
                entry = backup(work / "run" / "weights" / f"{name}.pt", sup / "checkpoints", done)
                if entry:
                    manifest[entry["file"]] = entry
            status = {"state": "running", "epochs": epochs, "epochs_done": done, "restarts": restarts,
                      "elapsed_s": round(time.time() - started), "free_ram_gb": round(free, 2), "tree_rss_gb": round(rss, 2),
                      "last_row": last, "updated_utc": stamp}  # fmt: skip
            (sup / "status.json").write_text(json.dumps(status, indent=1), encoding="utf-8")
            time.sleep(args.poll)
        out.close()
        done, _ = epochs_done(results)
        result_file = work / "run_result.json"
        result = json.loads(result_file.read_text(encoding="utf-8")) if result_file.is_file() else None
        action = next_action(child.returncode, result, restarts, args.max_restarts, epochs, done)
        status |= {"state": action, "last_exit": child.returncode, "epochs_done": done}
        (sup / "status.json").write_text(json.dumps(status, indent=1), encoding="utf-8")
        (sup / "checkpoints.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
        if action == "done" or action.startswith("stop:"):
            break
        if action == "wait_ram":
            while lt.memory_gb()[1] < plan["min_free_gb"] + 2:
                time.sleep(args.poll)
        if result_file.is_file():
            result_file.rename(sup / f"run_result-segment{restarts}.json")
        restarts += 1
    status["mlflow"] = log_to_mlflow(plan, sup, work)
    (sup / "status.json").write_text(json.dumps(status, indent=1), encoding="utf-8")
    print(json.dumps(status))
    return 0 if status["state"] == "done" else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    for name in ("--receipt", "--bundle-zip", "--bundle-dir"):
        parser.add_argument(name, type=Path, required=True)
    parser.add_argument("--spot-report", type=Path)
    parser.add_argument("--out", type=Path, default=Path("runs"))
    parser.add_argument("--poll", type=float, default=60.0)
    parser.add_argument("--max-restarts", type=int, default=5)
    return run(parser.parse_args())


if __name__ == "__main__":
    sys.exit(main())
