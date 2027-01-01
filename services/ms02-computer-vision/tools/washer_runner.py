# ruff: noqa: E501
"""L15C.3D - host runner of the pre-registered Washer anomaly comparison (`.venv-train`). PREPARED, NOT RUN: it needs the owner's explicit GO.

  .venv-train/Scripts/python.exe services/ms02-computer-vision/tools/washer_runner.py --check          # T1/T2 evidence, no RAM needed, no container
  .venv-train/Scripts/python.exe services/ms02-computer-vision/tools/washer_runner.py --benchmark      # light benchmark (train/validation only), needs the RAM floor
  .venv-train/Scripts/python.exe services/ms02-computer-vision/tools/washer_runner.py --execute        # fit C1-C3, gates, lock, ONE test look  (after GO)
  ... --execute --conditional-c4 --owner-go-c4                                                          # PatchCore 384, only by the pre-registered rule

Owner-approved exception (L15C.3D only): `--min-free-ram-gib 5` lowers the floor for the light benchmark and for the C1-C3 campaign; never below 5 GiB, never for
the conditional C4 (8 GiB), recorded in benchmark.json / the ledger / MLflow. Without the option the floor is 8 GiB. Resource monitor: every 2 s. Reuses the Screw runner's single-instance lock, sustained-RAM wait, resource monitor and Docker launcher. 8 GiB floor (no option to lower it), 7 GiB container cap.
Exit codes: 0 done, 2 refused (preflight), 3 incomplete (waiting for RAM: run again), 4 another instance.
"""
from __future__ import annotations

import argparse
import atexit
import hashlib
import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
import screw_runner as sr  # noqa: E402

REPO = sr.REPO
EV = REPO / "evidence" / "l15c3d"
PLAN = REPO / "experiments/l15c3d/washer_comparison.json"
PREREG_PLAN_SHA = "d5dce927c699fb91a0ee80e3743ffa04a6507f8edd1b65afb4a3cefe1b95a022"
RESNET18_SHA = "f37072fd47e89c5e827621c5baffa7500819f7896bbacec160b1a16c560e07ec"
FLOOR_GIB = 8.0
MIN_EXCEPTION_FLOOR_GIB = 5.0  # the lowest floor the owner approved (L15C.3D only)
MONITOR_INTERVAL_S = 2
TOOL = "/repo/services/ms02-computer-vision/tools/washer_experiments.py"
IMAGE = sr.IMAGE
sr.EV, sr.LOCK = EV, EV / "runner.lock"  # the shared launcher mounts EV as /out and locks in it


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def load_json(p: Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8"))


def check_data(plan: dict) -> dict:
    """T1/T2: licence record, partitions, hashes and leakage, recomputed from the files on disk (no model, no scoring)."""
    gold = REPO / plan["data"]["gold_dir"]
    out: dict = {"parquet_hashes_match_preregistration": all(sha(gold / n) == h for n, h in plan["data"]["gold_parquet_sha256"].items())}
    frames = {n: pd.read_parquet(gold / f"{n}.parquet") for n in ("train", "validation", "test-official", "quarantine")}
    tr, va, te, qu = frames["train"], frames["validation"], frames["test-official"], frames["quarantine"]
    counts = {"train": len(tr), "validation": len(va), "test": len(te), "quarantine": len(qu), "test_normal": int((te.label == "normal").sum()), "test_anomalous": int((te.label == "anomalous").sum())}
    out["counts"], out["counts_match_preregistration"] = counts, counts == plan["data"]["partitions"]
    out["train_validation_normal_only"] = bool((tr.label == "normal").all() and (va.label == "normal").all() and (tr.scientific_split == "train").all() and (va.scientific_split == "validation").all())
    out["test_is_official_testing_set"] = bool((te.scientific_split == "test").all() and (te.source_category == "testing").all())
    groups = [set(f.duplicate_group) for f in (tr, va, te)]
    out["duplicate_group_overlap_train_validation_test"] = len(groups[0] & groups[1]) + len(groups[0] & groups[2]) + len(groups[1] & groups[2])
    shas = [set(f.image_sha256) for f in (tr, va, te, qu)]
    out["image_sha256_shared_between_partitions"] = sum(len(shas[i] & shas[j]) for i in range(4) for j in range(i + 1, 4))
    bad = [r.image_id for f in frames.values() for r in f.itertuples() if sha(REPO / "datasets" / r.relative_image_path) != r.image_sha256]
    out["images_rehashed"], out["images_with_wrong_sha256"] = int(sum(len(f) for f in frames.values())), len(bad)
    lic = load_json(REPO / plan["data"]["licence_decision"])
    out["licence_decision"], out["training_allowed"] = lic["decision"], lic["training_allowed"]
    out["ok"] = bool(out["parquet_hashes_match_preregistration"] and out["counts_match_preregistration"] and out["train_validation_normal_only"] and out["test_is_official_testing_set"]
                     and out["duplicate_group_overlap_train_validation_test"] == 0 and out["image_sha256_shared_between_partitions"] == 0 and not bad and lic["training_allowed"] is True)
    return out


def preflight(plan: dict, need_ram: bool, floor: float = FLOOR_GIB) -> list[str]:
    problems = []
    if sha(PLAN) != PREREG_PLAN_SHA:
        problems.append("the plan differs from the pre-registered one")
    if need_ram and sr.free_ram_gb() < floor:
        problems.append(f"only {sr.free_ram_gb():.1f} GiB of RAM free, {floor:.0f} GiB required")
    if sr.psutil.disk_usage(str(REPO)).free / 2**30 < 8:
        problems.append("less than 8 GiB of disk free")
    if sha(REPO / "evidence/ms04-l07/weights/resnet18-f37072fd.pth") != RESNET18_SHA:
        problems.append("resnet18 weights failed their integrity check")
    if sr.subprocess.run(["docker", "info"], capture_output=True).returncode:
        problems.append("Docker is not available")
    data = check_data(plan)
    if not data["ok"]:
        problems.append("the data/licence check failed: " + json.dumps({k: v for k, v in data.items() if v is False or (isinstance(v, int) and v and "overlap" in k)})[:300])
    return problems


def load_ledger() -> dict:
    p = EV / "ledger.json"
    return load_json(p) if p.exists() else {"plan_sha256": sha(PLAN), "created": sr.now(), "budget_s": 3600, "spent_s": 0.0, "fit": {}, "test": {}, "events": []}


def save_ledger(ledger: dict) -> None:
    if ledger.get("_bench"):  # the light benchmark never touches the series ledger
        return
    EV.mkdir(parents=True, exist_ok=True)
    (EV / "ledger.json").write_text(json.dumps(ledger, indent=1), encoding="utf-8")


def mlflow_log(plan: dict, cand: str, kind: str, result: dict, extra: dict | None = None) -> str:
    import mlflow

    mlflow.set_tracking_uri("sqlite:///" + (REPO / "runs/l15c2/mlflow/mlflow.db").resolve().as_posix())
    mlflow.set_experiment(plan["mlflow"]["experiment"])
    with mlflow.start_run(run_name=f"{cand}-{kind}") as run:
        mlflow.set_tags({**plan["mlflow"]["tags"], "candidate": cand, "kind": kind, "plan_sha256": sha(PLAN), "dataset": plan["data"]["dataset"], **(extra or {})})
        mlflow.log_params({k: str(v) for k, v in result["parameters"].items()} | {"seed": result["seed"], "model_sha256": result.get("model_sha256", "")})
        for k in ("fit_seconds", "load_seconds", "peak_rss_mib", "train_images_fitted", "model_bytes", "validation_false_alerts_val_q95", "test_images_read"):
            if k in result:
                mlflow.log_metric(k, float(result[k]))
        for k, v in result.get("latency_ms", {}).items():
            mlflow.log_metric(f"latency_{k}_ms", v)
        if "split_half" in result:
            mlflow.log_metric("split_half_false_alert_rate_max", result["split_half"]["max"])
        if "test_metrics" in result:
            m = result["test_metrics"]
            mlflow.log_metric("auroc", m["auroc"])
            for n, op in m["policies"].items():
                mlflow.log_metrics({f"{n}/recall": op["recall"], f"{n}/fpr": op["fpr"], f"{n}/tp": op["tp"], f"{n}/fn": op["fn"], f"{n}/fp": op["fp"], f"{n}/tn": op["tn"],
                                    f"{n}/recall_wilson_lo": op["recall_wilson95"][0], f"{n}/recall_wilson_hi": op["recall_wilson95"][1], f"{n}/fpr_wilson_lo": op["fpr_wilson95"][0], f"{n}/fpr_wilson_hi": op["fpr_wilson95"][1]})
            for bg, v in m.get("by_background", {}).items():
                mlflow.log_metrics({f"background/{bg}/auroc": v["auroc"], f"background/{bg}/recall": v["recall"]})
        res = container_peak(EV / cand / "resources.csv")
        mlflow.log_metrics({f"monitor/{k}": v for k, v in res.items() if isinstance(v, (int, float))})
        out = EV / cand
        for name in ("result.json", "test_result.json", "resources.csv", "resources.log"):
            if (out / name).exists():
                mlflow.log_artifact(str(out / name), cand)
        return run.info.run_id


def gates(plan: dict, r: dict) -> dict:
    g = plan["selection"]["gates"]
    checks = {"split_half": r["split_half"]["max"] <= g["split_half_false_alert_rate_max"], "latency_p95": r["latency_ms"]["p95"] <= g["latency_p95_ms_max"],
              "peak_rss": r["peak_rss_mib"] <= g["peak_rss_gib_max"] * 1024, "fit_seconds": r["fit_seconds"] <= g["fit_seconds_max"]}
    return {**checks, "passed": all(checks.values())}


def run_container(ledger: dict, plan: dict, cand: str, args: list[str], name: str, timeout: int, floor: float) -> tuple[int, float] | None:
    """One container after the RAM floor held for the pre-registered time; None when the RAM never came."""
    if not sr.wait_ram_sustained(floor):
        return None
    ledger["events"].append({"at": sr.now(), "event": f"{name} start", "free_ram_gib": round(sr.free_ram_gb(), 2)})
    save_ledger(ledger)
    out = EV / cand
    out.mkdir(parents=True, exist_ok=True)
    rc, seconds = sr.docker_run([TOOL, *args], name, out / "resources.csv", min(timeout, max(60, int(plan["execution"]["total_budget_seconds"] - ledger["spent_s"]))), interval=MONITOR_INTERVAL_S)
    ledger["spent_s"] += seconds
    return rc, seconds


def container_peak(csv_path: Path) -> dict:
    """Peak container memory and CPU seen by the 20 s monitor, and the lowest host free RAM during the run."""
    if not csv_path.exists():
        return {}
    mem, cpu, free = [], [], []
    for line in csv_path.read_text(encoding="utf-8").splitlines()[1:]:
        parts = line.split(",")
        if len(parts) < 4:
            continue
        free.append(float(parts[1]))
        if parts[2].endswith("GiB"):
            mem.append(float(parts[2][:-3]) * 1024)
        elif parts[2].endswith("MiB"):
            mem.append(float(parts[2][:-3]))
        if parts[3].endswith("%"):
            cpu.append(float(parts[3][:-1]))
    return {"mem_mib_max": round(max(mem), 1) if mem else None, "cpu_pct_max": round(max(cpu), 1) if cpu else None, "host_free_gib_min": round(min(free), 2) if free else None, "samples": len(free)}


def benchmark(plan: dict, floor: float = FLOOR_GIB) -> int:
    """Light benchmark: 16 train + 8 validation images per candidate (never a test image), then an extrapolated budget."""
    ledger = {"events": [], "spent_s": 0.0, "_bench": True}
    (EV / "benchmark").mkdir(parents=True, exist_ok=True)
    rows = {}
    for c in plan["candidates"]:  # C1-C3 only: C4 stays an extrapolation until the owner asks for it
        cid = c["id"]
        out = EV / "benchmark" / cid
        out.mkdir(parents=True, exist_ok=True)
        res = run_container(ledger, plan, f"benchmark/{cid}", ["--candidate", cid, "--phase", "fit", "--out", f"/out/benchmark/{cid}", "--limit", "16"], f"l15c3d-bench-{cid.lower()}", 900, floor)
        if res is None:
            print(json.dumps({"incomplete": cid}))
            return 3
        r = load_json(out / "result.json") if (out / "result.json").exists() else {}
        n = max(1, r.get("train_images_fitted", 16))
        rows[cid] = {"rc": res[0], "wall_seconds": round(res[1], 1), "fit_seconds_per_image": round(r.get("fit_seconds", 0) / n, 3), "load_seconds_per_image": round(r.get("load_seconds", 0) / n, 3),
                     "peak_rss_mib": r.get("peak_rss_mib"), "latency_ms": r.get("latency_ms"), "model_bytes": r.get("model_bytes"),
                     "host_free_at_end": round(sr.free_ram_gb(), 2), "container_peak_mib_monitor": container_peak(out / "resources.csv")}
    full = plan["data"]["partitions"]["train"]
    est = {}
    for cid, v in rows.items():
        if v["rc"] != 0:
            est[cid] = {"status": f"benchmark failed rc {v['rc']}"}
            continue
        fit = (v["fit_seconds_per_image"] + v["load_seconds_per_image"]) * full
        est[cid] = {"fit_seconds_central": round(fit), "range_seconds": [round(fit * 0.7), round(fit * 1.4)], "peak_rss_gib_16_images": round(v["peak_rss_mib"] / 1024, 2), "note": "linear extrapolation from 16 images; +-40 % because the PatchCore coreset is super-linear"}
    (EV / "benchmark" / "benchmark.json").write_text(json.dumps({"measured_on_images": 16, "rows": rows, "estimate_full_train": est, "test_images_read": 0, "min_free_ram_gib": floor, "ram_floor_note": "owner-approved exception for this benchmark only" if floor < FLOOR_GIB else "default", "ram_hold_seconds": sr.RAM_HOLD_S,
                         "host_free_ram_gib_by_candidate": {k: v.get("host_free_at_end") for k, v in rows.items()}}, indent=1), encoding="utf-8")
    print(json.dumps(est))
    return 0


def execute(plan: dict, conditional: bool, floor: float = FLOOR_GIB) -> int:
    ledger = load_ledger()
    ledger["events"].append({"at": sr.now(), "event": "ram_floor", "min_free_ram_gib": floor, "default": FLOOR_GIB, "note": "owner-approved exception for L15C.3D" if floor < FLOOR_GIB else "default"})
    if floor < FLOOR_GIB:
        ledger["ram_floor_exception"] = {"min_free_ram_gib": floor, "default": FLOOR_GIB, "scope": "L15C.3D C1-C3 campaign only", "hold_seconds": sr.RAM_HOLD_S, "monitor_interval_s": MONITOR_INTERVAL_S}
    cands = [plan["conditional_candidate"]] if conditional else plan["candidates"]
    for c in cands:
        cid = c["id"]
        if cid in ledger["fit"]:
            continue
        if ledger["spent_s"] >= plan["execution"]["total_budget_seconds"]:
            ledger["fit"][cid] = {"status": "skipped_budget"}
            continue
        timeout = plan["execution"]["timeout_seconds_c4"] if conditional else plan["execution"]["timeout_seconds_per_run"]
        res = run_container(ledger, plan, cid, ["--candidate", cid, "--phase", "fit", "--out", f"/out/{cid}"], f"l15c3d-{cid.lower()}-fit", timeout, floor)
        if res is None:
            save_ledger(ledger)
            print(json.dumps({"incomplete": [cid]}))
            return 3
        rc, seconds = res
        entry = {"status": "ok" if rc == 0 and (EV / cid / "result.json").exists() else f"failed_rc_{rc}", "seconds": round(seconds, 1), "finished": sr.now()}
        if entry["status"] == "ok":
            r = load_json(EV / cid / "result.json")
            entry |= {"gates": gates(plan, r), "model_sha256": r["model_sha256"], "test_images_read": r["test_images_read"], "mlflow_run_id": mlflow_log(plan, cid, "fit", r, {"min_free_ram_gib": str(floor)})}
            if r["test_images_read"] != 0:
                entry["status"] = "INVALID_test_read_in_fit"
        ledger["fit"][cid] = entry
        ledger["events"].append({"at": sr.now(), "event": f"{cid} fit {entry['status']}"})
        save_ledger(ledger)
        failed_oom = [k for k, v in ledger["fit"].items() if v.get("status") == "failed_rc_137"]
        if len(failed_oom) >= 2:
            ledger["events"].append({"at": sr.now(), "event": "series stopped: two memory kills"})
            save_ledger(ledger)
            break
    passing = [c["id"] for c in cands if ledger["fit"].get(c["id"], {}).get("status") == "ok" and ledger["fit"][c["id"]]["gates"]["passed"]]
    lock_path = EV / ("selection_lock_c4.json" if conditional else "selection_lock.json")
    if not passing:
        (EV / "COMPLETE.json" if not conditional else EV / "COMPLETE_C4.json").write_text(json.dumps({"at": sr.now(), "verdict": "NO-GO: no candidate passed the validation-only gates; the test was never opened"}), encoding="utf-8")
        return 0
    if not lock_path.exists():  # the lock is written BEFORE any test access
        retained = passing[0]
        lock = {"locked_at": sr.now(), "plan_sha256": sha(PLAN), "retained": retained if not conditional else None, "second_look": conditional, "rule": "first passing candidate in a-priori order; thresholds frozen from validation normals",
                "candidates": {cid: {"model_sha256": ledger["fit"][cid]["model_sha256"], "policies": load_json(EV / cid / "result.json")["policies"], "second_look": conditional} for cid in passing}}
        lock_path.write_text(json.dumps(lock, indent=1), encoding="utf-8")
        ledger["events"].append({"at": sr.now(), "event": "lock written", "retained": lock["retained"]})
        save_ledger(ledger)
    for cid in passing:
        if cid in ledger["test"]:  # a started test look is final, whatever its outcome
            continue
        ledger["test"][cid] = {"status": "started", "at": sr.now()}
        save_ledger(ledger)
        res = run_container(ledger, plan, cid, ["--candidate", cid, "--phase", "test", "--out", f"/out/{cid}", "--lock", f"/out/{lock_path.name}"], f"l15c3d-{cid.lower()}-test", 1800, floor)
        if res is None:  # the RAM never came and no test image was read: the look is not spent
            del ledger["test"][cid]
            save_ledger(ledger)
            print(json.dumps({"incomplete": [f"{cid} test"]}))
            return 3
        rc, seconds = res
        if rc == 0 and (EV / cid / "test_result.json").exists():
            r = load_json(EV / cid / "test_result.json")
            ledger["test"][cid] = {"status": "ok", "seconds": round(seconds, 1), "auroc": r["test_metrics"]["auroc"], "second_look": conditional, "mlflow_run_id": mlflow_log(plan, cid, "test", r, {"second_look": str(conditional), "min_free_ram_gib": str(floor)})}
        else:
            ledger["test"][cid] = {"status": f"failed_rc_{rc}", "second_look": conditional}
        save_ledger(ledger)
    (EV / ("COMPLETE_C4.json" if conditional else "COMPLETE.json")).write_text(json.dumps({"at": sr.now(), "retained": load_json(lock_path)["retained"], "tests": ledger["test"], "spent_s": round(ledger["spent_s"], 1)}), encoding="utf-8")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--benchmark", action="store_true")
    mode.add_argument("--execute", action="store_true")
    ap.add_argument("--min-free-ram-gib", type=float, default=FLOOR_GIB, help="benchmark only, owner-approved exception; refused with --execute")
    ap.add_argument("--conditional-c4", action="store_true")
    ap.add_argument("--owner-go-c4", action="store_true")
    a = ap.parse_args()
    plan = load_json(PLAN)
    if a.check:
        EV.mkdir(parents=True, exist_ok=True)
        data = check_data(plan)
        (EV / "data_check.json").write_text(json.dumps(data, indent=1), encoding="utf-8")
        print(json.dumps(data, indent=1))
        return 0 if data["ok"] else 2
    if (EV / "COMPLETE.json").exists() and not a.conditional_c4 and a.execute:
        print(json.dumps({"complete": load_json(EV / "COMPLETE.json")}))
        return 0
    floor = a.min_free_ram_gib
    if floor != FLOOR_GIB and (floor < MIN_EXCEPTION_FLOOR_GIB or a.conditional_c4 or a.check):
        print(json.dumps({"preflight_problems": [f"the lowered RAM floor is an owner exception: {MIN_EXCEPTION_FLOOR_GIB:.0f} GiB minimum, never for the conditional C4 (it keeps {FLOOR_GIB:.0f} GiB)"]}))
        return 2
    problems = preflight(plan, need_ram=True, floor=floor)
    if a.conditional_c4:
        done = load_json(EV / "COMPLETE.json") if (EV / "COMPLETE.json").exists() else None
        if not a.execute or not a.owner_go_c4 or not done or not done.get("retained"):
            problems.append("C4 needs --execute, --owner-go-c4 and a completed C1-C3 series with a retained candidate")
        else:
            m = load_json(EV / done["retained"] / "test_result.json")["test_metrics"]
            op, t = m["policies"]["val_q95"], plan["final_evaluation"]["exploratory_target"]
            if m["auroc"] >= t["auroc_min"] and op["recall"] >= t["recall_min_at_val_q95"] and op["fpr"] <= t["fpr_max_at_val_q95"]:
                problems.append("the retained candidate meets the exploratory target: C4 is not triggered")
    print(json.dumps({"preflight_problems": problems, "free_ram_gib": round(sr.free_ram_gb(), 2)}))
    if problems:
        return 2
    if not sr.acquire_lock():
        print(json.dumps({"refused": "another runner instance is active"}))
        return 4
    atexit.register(sr.release_lock)
    return benchmark(plan, floor) if a.benchmark else execute(plan, a.conditional_c4, floor)


if __name__ == "__main__":
    raise SystemExit(main())
