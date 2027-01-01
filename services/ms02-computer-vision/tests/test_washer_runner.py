# ruff: noqa: E501
"""L15C.3D guarantees of the Washer runner: licence block, validation-only selection, lock before test, single test look, conditional C4, benchmark isolation.
Needs psutil + pandas (run with the .venv-train packages on the path)."""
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
wr = importlib.util.module_from_spec(s := importlib.util.spec_from_file_location("washer_runner", TOOLS / "washer_runner.py"))
s.loader.exec_module(wr)
we = importlib.util.module_from_spec(s2 := importlib.util.spec_from_file_location("washer_experiments", TOOLS / "washer_experiments.py"))
s2.loader.exec_module(we)
PLAN = json.loads(wr.PLAN.read_text(encoding="utf-8"))


def op(recall, fpr):
    return {"recall": recall, "fpr": fpr, "tp": 1, "fn": 1, "fp": 0, "tn": 1}


@pytest.fixture
def env(tmp_path, monkeypatch):
    ev = tmp_path / "ev"
    monkeypatch.setattr(wr, "EV", ev)
    monkeypatch.setattr(wr.sr, "EV", ev)
    monkeypatch.setattr(wr.sr, "LOCK", ev / "runner.lock")
    monkeypatch.setattr(wr, "preflight", lambda plan, need_ram, floor=8.0: [])
    monkeypatch.setattr(wr.sr, "wait_ram_sustained", lambda *a, **k: True)
    monkeypatch.setattr(wr, "mlflow_log", lambda *a, **k: "run")
    state = {"calls": [], "gates_ok": {"C1": True, "C2": True, "C3": True, "C4": True}, "test_seen_lock": [], "auroc": 0.95}

    def docker_run(args, name, csv, timeout, interval=20):
        state.setdefault("intervals", []).append(interval)
        a = {args[i]: args[i + 1] for i in range(1, len(args) - 1, 2) if args[i].startswith("--")}
        cid, phase = a["--candidate"], a["--phase"]
        out = ev / (a["--out"].removeprefix("/out/"))
        out.mkdir(parents=True, exist_ok=True)
        state["calls"].append((cid, phase, "--limit" in a))
        if phase == "fit":
            bad = not state["gates_ok"][cid]
            (out / "result.json").write_text(json.dumps({"parameters": {"family": "x"}, "seed": 42, "model_sha256": f"m{cid}", "fit_seconds": 10, "peak_rss_mib": 1500, "latency_ms": {"p50": 100, "p95": 5000 if bad else 200},
                                                          "split_half": {"max": 0.1}, "policies": {"val_q95": 1.0, "val_q99": 1.2}, "test_images_read": 0, "train_images_fitted": 16 if "--limit" in a else 217, "load_seconds": 1.0, "model_bytes": 1}), encoding="utf-8")
        else:
            state["test_seen_lock"].append((ev / a["--lock"].removeprefix("/out/")).exists())
            (out / "test_result.json").write_text(json.dumps({"parameters": {"family": "x"}, "seed": 42, "test_images_read": 191, "test_metrics": {"auroc": state["auroc"], "policies": {"val_q95": op(0.9 if state["auroc"] >= 0.9 else 0.4, 0.05), "val_q99": op(0.8, 0.0)}}}), encoding="utf-8")
        return 0, 5.0

    monkeypatch.setattr(wr.sr, "docker_run", docker_run)
    monkeypatch.setattr(wr.sr.subprocess, "run", lambda *a, **k: type("R", (), {"returncode": 0})())
    return ev, state, monkeypatch


def run(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["washer_runner", *args])
    return wr.main()


def test_licence_block_stops_the_check(monkeypatch):
    monkeypatch.setattr(wr, "load_json", lambda p: {"decision": "BLOCKED", "training_allowed": False} if "licence" in str(p) else json.loads(Path(p).read_text(encoding="utf-8")))
    assert wr.check_data(PLAN)["ok"] is False


def test_real_data_check_passes_when_the_gold_exists():
    if not (wr.REPO / PLAN["data"]["gold_dir"]).exists():
        pytest.skip("local Gold partitions absent")
    assert wr.check_data(PLAN)["ok"] is True


def test_lock_is_written_before_the_test_and_retained_is_first_passing(env):
    ev, st, mp = env
    st["gates_ok"]["C1"] = False  # PatchCore fails a validation-only gate: PaDiM is retained
    assert run(mp, "--execute") == 0
    lock = json.loads((ev / "selection_lock.json").read_text(encoding="utf-8"))
    assert lock["retained"] == "C2" and set(lock["candidates"]) == {"C2", "C3"} and all(st["test_seen_lock"])
    assert not any(c == "C1" and p == "test" for c, p, _ in st["calls"])


def test_no_candidate_passing_never_opens_the_test(env):
    ev, st, mp = env
    st["gates_ok"] = dict.fromkeys(st["gates_ok"], False)
    assert run(mp, "--execute") == 0
    assert "NO-GO" in json.loads((ev / "COMPLETE.json").read_text(encoding="utf-8"))["verdict"]
    assert not any(p == "test" for _, p, _ in st["calls"]) and not (ev / "selection_lock.json").exists()


def test_single_test_look_per_candidate_even_after_a_crash(env):
    ev, st, mp = env
    assert run(mp, "--execute") == 0
    n_tests = sum(1 for _, p, _ in st["calls"] if p == "test")
    assert n_tests == 3
    (ev / "COMPLETE.json").unlink()  # simulate a crash after the tests
    assert run(mp, "--execute") == 0
    assert sum(1 for _, p, _ in st["calls"] if p == "test") == n_tests
    assert sum(1 for _, p, _ in st["calls"] if p == "fit") == 3


def test_conditional_c4_is_refused_without_go_or_when_the_target_is_met(env):
    ev, st, mp = env
    assert run(mp, "--execute") == 0  # auroc 0.95: target met
    assert run(mp, "--execute", "--conditional-c4") == 2  # no owner GO
    assert run(mp, "--execute", "--conditional-c4", "--owner-go-c4") == 2  # target met: not triggered
    assert not any(c == "C4" for c, _, _ in st["calls"])


def test_conditional_c4_runs_as_a_flagged_second_look_when_triggered(env):
    ev, st, mp = env
    st["auroc"] = 0.8  # retained candidate misses the exploratory target
    assert run(mp, "--execute") == 0
    assert run(mp, "--execute", "--conditional-c4", "--owner-go-c4") == 0
    lock4 = json.loads((ev / "selection_lock_c4.json").read_text(encoding="utf-8"))
    assert lock4["second_look"] is True and lock4["retained"] is None and ("C4", "test", False) in st["calls"]
    assert json.loads((ev / "ledger.json").read_text(encoding="utf-8"))["test"]["C4"]["second_look"] is True


def test_benchmark_reads_no_test_and_leaves_the_series_ledger_alone(env):
    ev, st, mp = env
    assert run(mp, "--benchmark") == 0
    assert all(p == "fit" and limited for _, p, limited in st["calls"]) and [c for c, _, _ in st["calls"]] == ["C1", "C2", "C3"]
    assert not (ev / "ledger.json").exists()
    bench = json.loads((ev / "benchmark/benchmark.json").read_text(encoding="utf-8"))
    assert bench["test_images_read"] == 0 and bench["min_free_ram_gib"] == 8.0 and bench["ram_floor_note"] == "default"


def test_lowered_floor_is_a_traced_exception_for_c1_c3_only(env):
    ev, st, mp = env
    assert run(mp, "--benchmark", "--min-free-ram-gib", "5") == 0
    bench = json.loads((ev / "benchmark/benchmark.json").read_text(encoding="utf-8"))
    assert bench["min_free_ram_gib"] == 5.0 and "exception" in bench["ram_floor_note"] and bench["ram_hold_seconds"] == 60
    assert run(mp, "--execute", "--min-free-ram-gib", "4") == 2  # never below 5 GiB
    assert not (ev / "ledger.json").exists()
    assert run(mp, "--execute", "--min-free-ram-gib", "5") == 0
    ledger = json.loads((ev / "ledger.json").read_text(encoding="utf-8"))
    assert ledger["ram_floor_exception"]["min_free_ram_gib"] == 5.0 and ledger["ram_floor_exception"]["scope"].startswith("L15C.3D")
    assert any(e["event"] == "ram_floor" and e["min_free_ram_gib"] == 5.0 for e in ledger["events"])
    assert set(st["intervals"]) == {2}  # the resource monitor samples every 2 s


def test_conditional_c4_never_gets_the_lowered_floor(env):
    ev, st, mp = env
    st["auroc"] = 0.8
    assert run(mp, "--execute", "--min-free-ram-gib", "5") == 0
    assert run(mp, "--execute", "--conditional-c4", "--owner-go-c4", "--min-free-ram-gib", "5") == 2
    assert not any(c == "C4" for c, _, _ in st["calls"])


def test_default_floor_is_8_gib_without_the_option(env):
    ev, st, mp = env
    assert run(mp, "--execute") == 0
    ledger = json.loads((ev / "ledger.json").read_text(encoding="utf-8"))
    assert "ram_floor_exception" not in ledger and any(e["event"] == "ram_floor" and e["min_free_ram_gib"] == 8.0 for e in ledger["events"])


def test_pure_helpers():
    scores = {f"i{k:02d}": float(k) for k in range(20)}
    assert we.split_half_stability(scores)["max"] <= 0.5
    pol = we.policies_from(list(scores.values()))
    assert pol["val_q95"] <= pol["val_q99"]
