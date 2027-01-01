"""Pandera checks on harmonised detection sources and their partitions."""

import importlib.util
from pathlib import Path

import pandas as pd
import pytest

spec = importlib.util.spec_from_file_location(
    "detection_release", Path(__file__).parents[1] / "tools/detection_release.py"
)
dr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dr)


def source(root, names, label="1 0.5 0.5 0.2 0.2\n"):
    (root / "images").mkdir(parents=True)
    (root / "labels").mkdir()
    rows = []
    for index, name in enumerate(names):
        (root / "images" / name).write_bytes(b"x")
        (root / "labels" / (Path(name).stem + ".txt")).write_text(label)
        rows.append(f"{name},nut,{index:064x},{index:016x},{index:016x},g{index // 2},2,single")
    header = "image,class,sha256,dhash,dhash_inv,group_id,group_size,evidence\n"
    (root / "groups.csv").write_text(header + "\n".join(rows) + "\n")
    (root / "provenance.csv").write_text("image,source_group,original_split\n"
                                         + "".join(f"{n},{Path(n).stem},train\n" for n in names))
    return root


def assignments(rows):
    return pd.DataFrame(rows, columns=["image", "split"])


def test_a_consistent_source_and_partition_validate(tmp_path):
    root = source(tmp_path / "s", ["a.jpg", "b.jpg", "c.jpg", "d.jpg"])
    report = dr.validate({"s": root}, assignments([("s/a.jpg", "train"), ("s/b.jpg", "train"), ("s/c.jpg", "valid"),
                                                   ("s/d.jpg", "valid")]))  # fmt: skip
    assert report["ok"] and report["per_split"] == {"train": 2, "valid": 2}


def test_a_group_crossing_partitions_is_refused(tmp_path):
    root = source(tmp_path / "s", ["a.jpg", "b.jpg"])
    with pytest.raises(dr.ReleaseError, match="cross partitions"):
        dr.validate({"s": root}, assignments([("s/a.jpg", "train"), ("s/b.jpg", "valid")]))


def test_unknown_images_and_bad_splits_are_refused(tmp_path):
    root = source(tmp_path / "s", ["a.jpg", "b.jpg"])
    with pytest.raises(dr.ReleaseError, match="unknown images"):
        dr.validate({"s": root}, assignments([("s/zzz.jpg", "train")]))
    with pytest.raises(dr.ReleaseError, match="isin"):
        dr.validate({"s": root}, assignments([("s/a.jpg", "dev")]))


def test_an_invalid_box_and_a_missing_label_are_refused(tmp_path):
    bad = source(tmp_path / "bad", ["a.jpg", "b.jpg"], label="9 0.5 0.5 0.2 0.2\n")
    with pytest.raises(dr.ReleaseError, match="class_id"):
        dr.validate({"s": bad}, assignments([("s/a.jpg", "train"), ("s/b.jpg", "train")]))
    wide = source(tmp_path / "wide", ["a.jpg", "b.jpg"], label="1 0.5 0.5 1.4 0.2\n")
    with pytest.raises(dr.ReleaseError, match="in_range"):
        dr.validate({"s": wide}, assignments([("s/a.jpg", "train")]))
    root = source(tmp_path / "s", ["a.jpg", "b.jpg"])
    (root / "labels" / "a.txt").unlink()
    with pytest.raises(dr.ReleaseError, match="no label file"):
        dr.validate({"s": root}, assignments([("s/a.jpg", "train"), ("s/b.jpg", "train")]))


def test_byte_identical_images_in_two_partitions_are_refused(tmp_path):
    root = source(tmp_path / "s", ["a.jpg", "b.jpg", "c.jpg", "d.jpg"])
    text = (root / "groups.csv").read_text().replace(f"{2:064x}", f"{0:064x}")
    (root / "groups.csv").write_text(text)
    with pytest.raises(dr.ReleaseError, match="byte-identical"):
        dr.validate({"s": root}, assignments([("s/a.jpg", "train"), ("s/b.jpg", "train"), ("s/c.jpg", "valid"),
                                              ("s/d.jpg", "valid")]))  # fmt: skip
