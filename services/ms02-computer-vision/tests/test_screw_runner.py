# ruff: noqa: E501
"""Resume / single-look guarantees of the L15C.3B host runner (needs psutil + pandas: run with the .venv-train packages on the path)."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

pytest.importorskip("psutil")
pytest.importorskip("pandas")
TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))
spec = importlib.util.spec_from_file_location("screw_runner", TOOLS / "screw_runner.py")
sr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sr)


def fake_result(exp, auroc):
    pol = {"recall": 0.7, "fpr": 0.0, "tp": 40, "fn": 21, "fp": 0}
    m = {"auroc": auroc, "policies": {"val_q95": pol, "val_q99": pol, "norm_q90": pol}, "by_defect_type": {}, "by_area_tertile": {}}
    return {"dev_metrics": m, "latency_ms": {"p95": 50.0}, "peak_rss_mib": 900, "fit_seconds": 10, "confirm_ids_read": 0, "parameters": {}, "model_sha256": "x", "weights_sha256": "w",
            "policies": {"val_q95": 2.0, "val_q99": 2.1, "norm_q90": 1.9}}


@pytest.fixture
def env(tmp_path, monkeypatch):
    ev = tmp_path / "ev"
    monkeypatch.setattr(sr, "EV", ev)
    monkeypatch.setattr(sr, "LOCK", ev / "runner.lock")
    monkeypatch.setattr(sr, "preflight", lambda: [])
    monkeypatch.setattr(sr, "wait_ram_sustained", lambda *a, **k: True)
    monkeypatch.setattr(sr, "mlflow_log", lambda *a, **k: "run")
    ref = {"dev": {"metrics": {"auroc": 0.80, "policies": {"val_q95": {"recall": 0.5, "fpr": 0.0}}}}, "confirm": {"metrics": {}}}
    monkeypatch.setattr(sr, "reference_dev_and_confirm", lambda: ref)
    calls = []

    def docker_run(args, name, csv, timeout):
        calls.append((name, args))
        exp = args[args.index("--experiment") + 1]
        out = ev / exp
        out.mkdir(parents=True, exist_ok=True)
        if "confirm" in args:
            (out / "confirm_result.json").write_text(json.dumps({"confirm_metrics": {"auroc": 0.9}}), encoding="utf-8")
        else:
            (out / "result.json").write_text(json.dumps(fake_result(exp, 0.80 + (0.1 if exp == "E3" else 0.0))), encoding="utf-8")
        return 0, 10.0

    monkeypatch.setattr(sr, "docker_run", docker_run)
    monkeypatch.setattr(sys, "argv", ["screw_runner", "--execute", "--min-free-ram-gb", "5"])
    return ev, calls


def test_full_run_confirm_once_then_complete_is_final(env):
    ev, calls = env
    assert sr.main() == 0
    assert (ev / "COMPLETE.json").exists() and (ev / "selection_lock.json").exists()
    confirms = [c for c in calls if "confirm" in c[1]]
    assert len(confirms) == 1
    n = len(calls)
    assert sr.main() == 0  # a finished series is final: nothing runs again
    assert len(calls) == n


def test_resume_after_crash_never_repeats_confirm(env):
    ev, calls = env
    assert sr.main() == 0
    (ev / "COMPLETE.json").unlink()  # simulate a crash right after the confirm container: lock present, no completion marker
    n_confirm = len([c for c in calls if "confirm" in c[1]])
    sr.preflight = lambda: []
    assert sr.main() == 0
    assert len([c for c in calls if "confirm" in c[1]]) == n_confirm == 1
    assert "single look already spent" in json.loads((ev / "COMPLETE.json").read_text(encoding="utf-8"))["confirm"]


def test_low_ram_is_incomplete_and_never_selects(env, monkeypatch):
    ev, calls = env
    monkeypatch.setattr(sr, "wait_ram_sustained", lambda *a, **k: False)
    assert sr.main() == 3
    assert not (ev / "selection.json").exists() and not (ev / "COMPLETE.json").exists() and not calls
    monkeypatch.setattr(sr, "wait_ram_sustained", lambda *a, **k: True)
    assert sr.main() == 0  # skipped_low_ram experiments are retried
    assert (ev / "selection.json").exists()


def test_failed_experiment_is_final_and_not_replayed(env, monkeypatch):
    ev, calls = env
    real = sr.docker_run

    def flaky(args, name, csv, timeout):
        if "E2a" in args:
            return 1, 5.0
        return real(args, name, csv, timeout)

    monkeypatch.setattr(sr, "docker_run", flaky)
    sr.main()
    n_e2a = len([c for c in calls if "E2a" in c[1]])
    (ev / "COMPLETE.json").unlink()
    sr.main()
    assert n_e2a == 0  # the flaky wrapper does not append to `calls`; E2a stays failed
    assert json.loads((ev / "ledger.json").read_text(encoding="utf-8"))["experiments"]["E2a"]["status"].startswith("failed")


def test_single_instance_lock_refuses_live_holder(env, monkeypatch):
    ev, _ = env
    ev.mkdir(parents=True, exist_ok=True)
    import os

    import psutil

    parent = psutil.Process(os.getpid()).parent()
    monkeypatch.setattr(sr, "LOCK", ev / "runner.lock")
    sr.LOCK.write_text(json.dumps({"pid": parent.pid, "since": "x"}), encoding="utf-8")
    monkeypatch.setattr(psutil.Process, "cmdline", lambda self: ["python", "screw_runner.py"])
    assert sr.acquire_lock() is False
    sr.LOCK.write_text(json.dumps({"pid": 999999, "since": "x"}), encoding="utf-8")
    assert sr.acquire_lock() is True
