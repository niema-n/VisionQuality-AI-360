"""The local CPU training tool refuses without a signed receipt, plans the CPU configuration and reads the resources."""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
import test_exploratory as te  # noqa: E402

spec = importlib.util.spec_from_file_location("local_train", HERE.parent / "tools" / "local_train.py")
lt = importlib.util.module_from_spec(spec)
sys.modules["local_train"] = lt
spec.loader.exec_module(lt)
pytestmark = pytest.mark.skipif(not te.NOTEBOOK.exists(), reason="notebook not present in this checkout")
built = te.built


def test_docker_and_ollama_output_are_parsed_and_the_advice_names_what_to_free():
    stats = lt.parse_docker_stats("cvat_server 1.308GiB / 15.45GiB\nredis 10.46MiB / 15GiB\nbig 2.106GiB / 15.45GiB\n")
    assert stats == [("big", 2.11), ("cvat_server", 1.31), ("redis", 0.01)]
    assert lt.parse_ollama_ps("NAME ID SIZE PROCESSOR UNTIL\nqwen3-vl:2b abc 2.0 GB 100% CPU 4 minutes\n") == [
        "qwen3-vl:2b"
    ]
    low = lt.resource_report(31.6, 5.0, stats, ["qwen3-vl:2b"])
    assert not low["enough_for_training"] and len(low["advice"]) == 3
    assert lt.resource_report(31.6, 10.2, stats, [])["enough_for_training"]
    total, free = lt.memory_gb() if sys.platform == "win32" else (1.0, 1.0)
    assert total >= free > 0


def test_the_estimate_extrapolates_a_benchmark_and_suggests_a_margin():
    result = lt.estimate(seconds=300, images=250, train_list=2500, valid=500, epochs=30)
    assert result["seconds_per_train_image"] == 1.2 and result["minutes_per_epoch"] == 53.5
    assert result["hours_total"] == 26.8 and result["suggested_max_hours"] == 31


def local_receipt(out, tmp_path, **change):
    draft = json.loads((out / "qualification.draft.json").read_text(encoding="utf-8"))
    receipt = lt.local_receipt(draft) | change
    path = tmp_path / "qualification.local.json"
    path.write_text(json.dumps(receipt))
    return path


def test_the_local_draft_has_the_cpu_configuration_and_no_budget(built, tmp_path):
    out, *_ = built
    draft = json.loads(local_receipt(out, tmp_path).read_text())
    assert (draft["compute"], draft["imgsz"], draft["batch"], draft["workers"]) == ("local_cpu", 416, 4, 2)
    assert draft["max_hours"] is None and draft["decision"] == "NO-GO"


def test_the_plan_is_cpu_resumable_tracked_with_plots_and_benchmark_and_train_are_apart(built, tmp_path):
    out, *_ = built
    receipt = json.loads(local_receipt(out, tmp_path, max_hours=10).read_text())
    plan = lt.train_plan(receipt, out / "bundle", tmp_path / "runs")
    args = plan["train_args"]
    assert args["device"] == "cpu" and args["imgsz"] == 416 and args["batch"] == 4 and args["workers"] == 2
    assert (
        args["save_period"] == 1
        and args["plots"] is True
        and plan["resume"] is False
        and plan["budget_seconds"] == 36000
    )
    assert plan["mlflow"]["tracking_uri"].startswith("sqlite:///")
    assert plan["mlflow"]["artifact_root"].startswith("file:")
    work = tmp_path / "runs" / "l15c2" / "train"
    lines = (work / "train_balanced.txt").read_text().split()
    assert len(lines) == plan["train_list"] and all("/train/" in line.replace("\\", "/") for line in lines)
    assert "valid/images" in (work / "exploratory.yaml").read_text()
    bench = lt.train_plan(receipt, out / "bundle", tmp_path / "runs", benchmark=True)
    assert bench["train_args"]["epochs"] == 1 and bench["work_dir"] != plan["work_dir"]
    assert (tmp_path / "runs" / "l15c2" / "benchmark" / "valid_benchmark.txt").is_file()
    assert (work / "train_balanced.txt").read_text().split() == lines, "the benchmark did not touch the train folder"
    last = work / "run" / "weights"
    last.mkdir(parents=True)
    (last / "last.pt").write_bytes(b"x")
    assert lt.train_plan(receipt, out / "bundle", tmp_path / "runs")["resume"] is True
    assert lt.train_plan(receipt, out / "bundle", tmp_path / "runs", benchmark=True)["resume"] is False


def test_the_calibration_list_is_train_only_and_the_check_rejects_a_valid_image(built, tmp_path):
    out, *_ = built
    receipt = json.loads(local_receipt(out, tmp_path, max_hours=10).read_text())
    lt.train_plan(receipt, out / "bundle", tmp_path / "runs")
    work = tmp_path / "runs" / "l15c2" / "train"
    assert lt.calibration_problems(work / "calibration_train.txt", work / "dataset") == []
    yaml = (work / "calibration.yaml").read_text()
    assert "valid" not in yaml.replace("val:", "")
    valid_image = next((work / "dataset" / "valid" / "images").iterdir())
    bad = tmp_path / "bad.txt"
    bad.write_text(f"{valid_image.resolve()}\n")
    assert "not in train" in lt.calibration_problems(bad, work / "dataset")[0]


def test_a_stratified_subset_keeps_every_class_and_is_deterministic():
    images = (
        {f"a{i}": {0} for i in range(200)} | {f"w{i}": {3} for i in range(12)} | {f"n{i}": {1, 2} for i in range(60)}
    )
    subset = lt.stratified_subset(images, 0.1, 5, seed=1)
    classes = {c for v in subset.values() for c in v}
    assert classes == {0, 1, 2, 3} and sum(1 for v in subset.values() if 3 in v) >= 5
    assert len(subset) >= round(len(images) * 0.1) and subset == lt.stratified_subset(images, 0.1, 5, seed=1)


def test_the_unpacked_folder_must_be_exactly_the_qualified_zip(built):
    out, *_ = built
    assert lt.verify_dir_matches_zip(out / "bundle.zip", out / "bundle") == []
    (out / "bundle" / "extra.txt").write_text("x")
    assert any("not in the ZIP" in p for p in lt.verify_dir_matches_zip(out / "bundle.zip", out / "bundle"))
    (out / "bundle" / "extra.txt").unlink()
    label = next((out / "bundle" / "train" / "labels").iterdir())
    original = label.read_text()
    label.write_text("0 0.1 0.1 0.2 0.2\n")
    assert any("differs" in p for p in lt.verify_dir_matches_zip(out / "bundle.zip", out / "bundle"))
    label.write_text(original)
    label.unlink()
    assert any("not in the folder" in p for p in lt.verify_dir_matches_zip(out / "bundle.zip", out / "bundle"))
    label.write_text(original)


def test_the_time_budget_is_counted_across_resumes_and_a_resume_must_match_the_run():
    ledger = {"segments": [{"seconds": 1000}, {"seconds": 2000.5}]}
    assert lt.ledger_used(ledger) == 3000.5 and lt.remaining_seconds(ledger, 3600) == pytest.approx(599.5)
    assert lt.remaining_seconds(ledger, 100) == 0
    saved = {"train_list_sha256": "a", "receipt_sha256": "r", "args": {"imgsz": 416, "batch": 4, "seed": 42},
             "versions": {"torch": "2.16", "ultralytics": "8.4.250"}}  # fmt: skip
    assert lt.resume_problems(saved, dict(saved), {"imgsz": 416, "batch": 4, "seed": 42}) == []
    changed = saved | {"train_list_sha256": "b", "versions": {"torch": "2.17", "ultralytics": "8.4.250"}}
    problems = " ".join(lt.resume_problems(saved, changed, {"imgsz": 640, "batch": 4, "seed": 42}))
    assert "train_list_sha256" in problems and "versions" in problems and "imgsz=640" in problems


def test_the_environment_lock_reports_any_difference():
    lock = "# frozen\ntorch==2.16.0+cpu\nultralytics==8.4.250\nPyYAML==6.0.3\n"
    assert lt.env_problems(lock, {"torch": "2.16.0+cpu", "ultralytics": "8.4.250", "pyyaml": "6.0.3"}) == []
    assert lt.env_problems(lock, {"torch": "2.17", "ultralytics": "8.4.250"}) == [
        "torch: lock 2.16.0+cpu, installed 2.17", "PyYAML: lock 6.0.3, installed None"]  # fmt: skip


def test_nothing_runs_without_a_signed_receipt_and_a_budget(built, tmp_path, capsys, monkeypatch):
    out, *_ = built
    receipt = local_receipt(out, tmp_path)
    argv = ["local_train", "benchmark", "--receipt", str(receipt), "--bundle-zip", str(out / "bundle.zip"),
            "--bundle-dir", str(out / "bundle"), "--out", str(tmp_path / "runs"), "--execute"]  # fmt: skip
    monkeypatch.setattr(sys, "argv", argv)
    monkeypatch.setattr(lt, "collect_resources", lambda: {"enough_for_training": True})
    monkeypatch.setattr(lt, "execute", lambda *a, **k: pytest.fail("a training must not start"))
    assert lt.main() == 2
    err = capsys.readouterr().err
    assert "refused" in err and "exploratory_training_authorized" in err and "budget" in err


def test_the_local_preflight_needs_the_cpu_fields_and_bounds_the_budget(built, tmp_path):
    out, *_ = built
    signed = {g: "GO" for g in lt.pf.cr.EXPLORATORY_GATES} | {"sources_admitted": ["mendeley_bolts", "mvtec_screws"]}
    ok = local_receipt(out, tmp_path, max_hours=20, **signed)
    assert lt.pf.preflight(out / "bundle.zip", ok, local=True)["ready"] is True
    faults = (
        ({"max_hours": 100}, "budget"),
        ({"compute": "colab"}, "local_cpu"),
        ({"batch": 64}, "local_cpu"),
        ({"max_hours": None}, "budget"),
    )
    for change, fragment in faults:
        bad = local_receipt(out, tmp_path, **(signed | {"max_hours": 20} | change))
        report = lt.pf.preflight(out / "bundle.zip", bad, local=True)
        assert not report["ready"] and fragment in " ".join(report["blocking"])
    assert not lt.pf.preflight(out / "bundle.zip", ok)["ready"], "without --local the Colab cap of 2 h applies"


def test_the_view_keeps_the_qualified_folder_untouched_even_if_a_cache_is_written(built, tmp_path):
    out, *_ = built
    receipt = json.loads(local_receipt(out, tmp_path, max_hours=2).read_text())
    plan = lt.train_plan(receipt, out / "bundle", tmp_path / "runs")
    view = Path(plan["work_dir"]) / "dataset"
    (view / "train" / "labels.cache").write_bytes(b"cache")  # what Ultralytics does next to the labels
    assert lt.verify_dir_matches_zip(out / "bundle.zip", out / "bundle") == []
    assert (view / "train" / "images").is_dir() and not (out / "bundle" / "train" / "labels.cache").exists()
    assert str(view.resolve().as_posix()) in (view.parent / "exploratory.yaml").read_text()


def test_the_guard_stops_on_time_ram_or_the_size_of_the_process_tree():
    assert lt.guard_reason(100, 7200, 9.0, 3.0, 2.0, 6.0) is None
    assert "time budget" in lt.guard_reason(7200, 7200, 9.0, 3.0, 2.0, 6.0)
    assert "free RAM" in lt.guard_reason(100, 7200, 1.5, 3.0, 2.0, 6.0)
    assert "process tree" in lt.guard_reason(100, 7200, 9.0, 6.5, 2.0, 6.0)
    assert lt.guard_reason(10**6, 0, 9.0, 1.0, 2.0, 6.0) is None, (
        "no budget set means no time stop (the gate requires one)"
    )


def test_the_full_training_needs_a_good_benchmark_that_fits_the_time_budget():
    good = {"benchmark": True, "train_seconds": 300, "val_seconds": 20, "train_list": 250, "valid_images": 50,
            "peak_tree_rss_gb": 3.0, "classes_in_train_list": [0, 1, 2, 3], "stopped_because": None}  # fmt: skip
    receipt = {"max_rss_gb": 6.0, "epochs": 30, "max_hours": 100}
    est = lt.full_run_estimate(good, 2500, 500, 30)
    assert est["minutes_per_epoch"] == pytest.approx((1.2 * 2500 + 0.4 * 500) / 60, abs=0.1)
    assert lt.benchmark_problems(good, receipt, 2500, 500) == []
    assert "no successful benchmark" in lt.benchmark_problems(None, receipt, 2500, 500)[0]
    cases = (({"stopped_because": "free RAM 1.0 GB under the floor"}, "stopped"), ({"val_seconds": 0}, "both training"),
             ({"classes_in_train_list": [0, 1]}, "four classes"),
             ({"peak_tree_rss_gb": 5.8}, "within 10 %"))  # fmt: skip
    for change, fragment in cases:
        assert fragment in " ".join(lt.benchmark_problems(good | change, receipt, 2500, 500))
    assert "exceeds max_hours" in lt.benchmark_problems(good, receipt | {"max_hours": 2}, 2500, 500)[0]


def test_the_resource_report_checks_disk_and_keeps_the_8_gb_ram_floor():
    ok = lt.resource_report(31.6, 8.0, [], [], disk_free=50, cpus=12)
    assert ok["enough_for_training"] and ok["cpu_threads"] == 12 and ok["disk_free_gb"] == 50
    assert not lt.resource_report(31.6, 7.9, [], [], disk_free=50)["enough_for_training"]
    low_disk = lt.resource_report(31.6, 20, [], [], disk_free=5)
    assert not low_disk["enough_for_training"] and "disk" in " ".join(low_disk["advice"])
    assert lt.MIN_FREE_GB == 8.0
