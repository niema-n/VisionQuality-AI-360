# ruff: noqa: E501
"""L15ter.C/D host driver (`.venv-train`): sequential CPU phases in the isolated image, each launched only when the RAM floor holds (default 8 GiB, never lowered here),
then the MLflow record. One instance at a time. Nothing is promoted, deployed or pushed.

  .venv-train/Scripts/python.exe ml/l15ter/run_cd.py [--wait-minutes 240]"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

import psutil

REPO = Path(__file__).resolve().parents[2]
OUT = REPO / "evidence/l15ter/run"
FLOOR_GIB, HOLD_S = 8.0, 60
IMAGE = "vq360-ml:l15ter"
LOCK = OUT / "driver.lock"


def free() -> float:
    return psutil.virtual_memory().available / 2**30


def wait_ram(deadline: float) -> bool:
    since = None
    while time.monotonic() < deadline:
        if free() >= FLOOR_GIB:
            since = since or time.monotonic()
            if time.monotonic() - since >= HOLD_S:
                return True
        else:
            since = None
        time.sleep(5)
    return False


def step(name: str, script: str, args: list[str], deadline: float, timeout: int, *, tolerate: set[int] | None = None) -> int:
    if not wait_ram(deadline):
        print(json.dumps({"blocked": name, "reason": f"{FLOOR_GIB:.0f} GiB of RAM were not available for {HOLD_S} s", "free_gib": round(free(), 2)}))
        return 99
    cmd = ["docker", "run", "--rm", "--network", "none", "--cpus", "4", "-m", "6g", "--user", "0", "-e", "PYTHONDONTWRITEBYTECODE=1", "-v", f"{REPO.as_posix()}:/repo:ro", "-v", f"{(REPO / 'datasets/ml/l15ter').as_posix()}:/data:ro",
           "-v", f"{(REPO / 'datasets/synthetic/l15ter').as_posix()}:/synthetic:ro", "-v", f"{OUT.as_posix()}:/out", "--entrypoint", "python", IMAGE, f"/repo/ml/l15ter/{script}", *args]
    started = time.perf_counter()
    rc = subprocess.run(cmd, env={**__import__("os").environ, "MSYS_NO_PATHCONV": "1"}, timeout=timeout, capture_output=True, text=True, encoding="utf-8", errors="replace")
    (OUT / f"{name}.log").write_text((rc.stdout or "")[-8000:] + "\n---\n" + (rc.stderr or "")[-3000:], encoding="utf-8")
    print(json.dumps({"step": name, "rc": rc.returncode, "seconds": round(time.perf_counter() - started, 1), "free_gib_after": round(free(), 2)}))
    return rc.returncode if rc.returncode not in (tolerate or set()) else 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--wait-minutes", type=float, default=240)
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    if LOCK.exists() and psutil.pid_exists(json.loads(LOCK.read_text())["pid"]):
        print(json.dumps({"refused": "another driver instance is running"}))
        return 4
    import os

    LOCK.write_text(json.dumps({"pid": os.getpid()}))
    deadline = time.monotonic() + a.wait_minutes * 60
    try:
        for name, script, args, timeout in (("design_checks", "verify_design.py", [], 900), ("bench", "train.py", ["bench"], 1800), ("fit", "train.py", ["fit"], 7200), ("test", "train.py", ["test"], 7200), ("report", "report.py", [], 900)):
            if name in ("fit", "test", "report") and (OUT / f"{name}.done").exists():
                continue
            if name == "design_checks" and (OUT / "design_checks.json").exists() and json.loads((OUT / "design_checks.json").read_text()).get("pass"):
                continue
            if name == "bench" and (OUT / "bench.json").exists():
                continue
            rc = step(name, script, args, deadline, timeout)
            if rc:
                return rc
            if name in ("fit", "test", "report"):
                (OUT / f"{name}.done").write_text("ok")
        subprocess.run([sys.executable, str(REPO / "ml/l15ter/mlflow_log.py"), str(OUT)], check=True)
    finally:
        LOCK.unlink(missing_ok=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
