"""The statistics describe what a bundle would contain and raise the evaluation-policy warnings."""

import importlib.util
import sys
from pathlib import Path

SPEC = importlib.util.spec_from_file_location("dataset_stats", Path(__file__).parents[1] / "tools" / "dataset_stats.py")
ds = importlib.util.module_from_spec(SPEC)
sys.modules["dataset_stats"] = ds
SPEC.loader.exec_module(ds)


def source(root, names):
    (root / "images").mkdir(parents=True)
    (root / "labels").mkdir()
    for index, name in enumerate(names):
        (root / "images" / name).write_bytes(b"x")
        (root / "labels" / (Path(name).stem + ".txt")).write_text(f"{index % 4} 0.5 0.5 0.1 0.1\n1 0.2 0.2 0.1 0.1\n")
    return root


def test_counts_per_source_split_and_class_and_the_policy_warnings(tmp_path):
    sources = {
        "webcam": source(tmp_path / "w", ["a.jpg", "b.jpg"]),
        "mvtec": source(tmp_path / "m", ["m1.png", "m2.png"]),
    }
    assign = {"webcam/a.jpg": "train", "webcam/b.jpg": "valid", "mvtec/m1.png": "train", "mvtec/m2.png": "test"}
    groups = {"webcam/a.jpg": "g1", "webcam/b.jpg": "g1", "mvtec/m1.png": "g2", "mvtec/m2.png": "g3"}
    report = ds.stats(sources, assign, groups)
    assert report["total_images"] == 4 and report["total_boxes"]["Nut"] == 6
    row = next(r for r in report["rows"] if (r["source"], r["split"]) == ("webcam", "valid"))
    assert row["images"] == 1 and row["Nut"] == 2 and row["Screw"] == 0 and row["Bolt"] == 0
    text = " | ".join(report["warnings"])
    assert "no Washer box" in text and "test contains images of non-webcam" in text and "1 group(s) cross" in text
    assert "| webcam | valid |" in ds.markdown(report)


def test_a_missing_assigned_image_is_reported(tmp_path):
    report = ds.stats({"a": source(tmp_path / "a", ["x.jpg"])}, {"x.jpg": "train", "y.jpg": "train"})
    assert any("do not exist" in w for w in report["warnings"])
