"""Cover the Edge Impulse converter and the dedup / group / split protocol with synthetic fixtures."""

import importlib.util
import json
import struct
import sys
import zlib
from pathlib import Path

import pytest

TOOLS = Path(__file__).parents[1] / "tools"


def load(name):
    spec = importlib.util.spec_from_file_location(name, TOOLS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


convert = load("edge_impulse_to_yolo")
protocol = load("dedup_group_split")


def png(path, width=96, height=96, seed=0):
    """A deterministic RGB PNG written with the standard library."""

    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    rows = b"".join(
        b"\x00" + bytes(((x * 7 + y * 3 + seed * 41) % 256) for x in range(width) for _ in range(3))
        for y in range(height)
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )


def export(tmp_path, entries):
    """entries: (folder, file name, label, box). Builds an Edge Impulse export with a root label file."""
    files = []
    for index, (folder, name, label, box) in enumerate(entries):
        png(tmp_path / folder / name, seed=index)
        files.append(
            {
                "path": f"{folder}/{name}",
                "name": name,
                "category": "training",
                "boundingBoxes": [{"label": label, **box}] if box else [],
            }
        )
    (tmp_path / "bounding_boxes.labels").write_text(json.dumps({"version": 1, "files": files}), encoding="utf-8")
    return tmp_path


BOX = {"x": 24, "y": 48, "width": 24, "height": 12}


def test_top_left_pixel_box_becomes_normalized_center_box():
    values, note = convert.to_yolo(BOX, 96, 96)
    assert note is None
    assert values == pytest.approx((36 / 96, 54 / 96, 24 / 96, 12 / 96))


def test_overflowing_box_is_clamped_and_degenerate_box_is_dropped():
    values, note = convert.to_yolo({"x": 90, "y": 90, "width": 20, "height": 20}, 96, 96)
    assert note == "clamped" and values[2] == pytest.approx(6 / 96)
    assert convert.to_yolo({"x": 96, "y": 10, "width": 5, "height": 5}, 96, 96) == (None, "degenerate_after_clamp")


def test_class_order_is_fixed_and_unknown_labels_are_refused():
    assert [convert.class_id(n) for n in ("bolt", "Nut", "SCREW", "washer")] == [0, 1, 2, 3]
    with pytest.raises(convert.ConversionError, match="unknown class"):
        convert.class_id("rivet")


def test_conversion_writes_unique_names_labels_manifest_and_data_yaml(tmp_path):
    source = export(
        tmp_path / "ei",
        [
            ("training", "1.png", "bolt", BOX),
            ("training", "1.png".replace("1", "2"), "nut", BOX),
            ("other", "1.png", "washer", BOX),
        ],
    )
    assignments = {"training/1.png": "train", "training/2.png": "valid", "other/1.png": "test"}
    manifest = convert.convert(source, assignments, tmp_path / "out")
    names = sorted(p.name for p in (tmp_path / "out").rglob("*.png"))
    assert len(names) == 3 and len(set(names)) == 3, "same Edge Impulse name in two classes must not collide"
    assert manifest["counts"] == {"train": 1, "valid": 1, "test": 1}
    label = next((tmp_path / "out" / "valid" / "labels").glob("*.txt")).read_text().split()
    assert label[0] == "1" and len(label) == 5
    assert "names: ['Bolt', 'Nut', 'Screw', 'Washer']" in (tmp_path / "out" / "data.yaml").read_text()
    assert all(len(item["source_sha256"]) == 64 for item in manifest["images"])


def test_missing_assignment_refuses_and_leaves_source_untouched(tmp_path):
    source = export(tmp_path / "ei", [("training", "1.png", "bolt", BOX), ("training", "2.png", "nut", BOX)])
    before = {p: p.read_bytes() for p in source.rglob("*") if p.is_file()}
    with pytest.raises(convert.ConversionError, match="no split assignment"):
        convert.convert(source, {"training/1.png": "train"}, tmp_path / "out")
    assert {p: p.read_bytes() for p in source.rglob("*") if p.is_file()} == before


def test_image_outside_the_export_and_double_listing_are_refused(tmp_path):
    source = export(tmp_path / "ei", [("training", "1.png", "bolt", BOX)])
    document = json.loads((source / "bounding_boxes.labels").read_text())
    document["files"].append({**document["files"][0]})
    (source / "bounding_boxes.labels").write_text(json.dumps(document))
    with pytest.raises(convert.ConversionError, match="listed twice"):
        convert.read_records(source)
    document["files"] = [{"path": "../escape.png", "name": "x", "category": "training", "boundingBoxes": []}]
    (source / "bounding_boxes.labels").write_text(json.dumps(document))
    with pytest.raises(convert.ConversionError):
        convert.read_records(source)


def test_non_empty_output_directory_is_refused(tmp_path):
    source = export(tmp_path / "ei", [("training", "1.png", "bolt", BOX)])
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "keep.txt").write_text("x")
    with pytest.raises(convert.ConversionError, match="not empty"):
        convert.convert(source, {"training/1.png": "train"}, tmp_path / "out")


def rows(count_per_class=12, classes=("bolt", "nut", "screw", "washer"), clusters=3):
    """Synthetic groups.csv rows: every `clusters` images of a class share a group."""
    result = []
    for c in classes:
        for i in range(count_per_class):
            result.append(
                {
                    "image": f"{c}_{i}.png",
                    "class": c,
                    "sha256": f"{c}{i:04d}".ljust(64, "0"),
                    "dhash": "0",
                    "group_id": f"g-{c}-{i // clusters}",
                    "group_size": clusters,
                    "evidence": "near",
                }
            )
    return result


def test_assignment_keeps_groups_whole_and_every_class_in_every_split():
    data = rows()
    result = protocol.assign(data, (0.5, 0.25, 0.25), seed=7)
    report = protocol.leakage_report(data, result)
    assert report["ok"], report
    for split in protocol.SPLITS:
        assert {
            c
            for key in report["images_per_split_and_class"]
            if key.startswith(split + "/")
            for c in [key.split("/")[1]]
        } == {"bolt", "nut", "screw", "washer"}


def test_assignment_is_deterministic_for_a_seed():
    data = rows(count_per_class=42)
    first = protocol.assign(data, seed=1)
    assert first == protocol.assign(data, seed=1)
    assert protocol.leakage_report(data, first)["ok"]


def test_too_few_groups_for_three_splits_fails_loudly():
    data = rows(count_per_class=4, clusters=2)
    with pytest.raises(protocol.ProtocolError, match="too few independent groups"):
        protocol.assign(data)


def test_leakage_audit_detects_crossing_groups_duplicates_and_heldout_overlap():
    data = rows(count_per_class=4, classes=("bolt",), clusters=2)
    split = [
        {"image": r["image"], "split": "train" if i % 2 == 0 else "test", "group_id": r["group_id"]}
        for i, r in enumerate(data)
    ]
    report = protocol.leakage_report(data, split, heldout_sha256={data[0]["sha256"]})
    assert not report["ok"] and report["problems"]["group_crosses_splits"] and report["problems"]["heldout_overlap"]


def test_analyze_groups_exact_and_near_duplicates(tmp_path):
    PIL = pytest.importorskip("PIL.Image")
    base = tmp_path / "imgs"
    base.mkdir()
    for index in range(3):
        image = PIL.new("L", (96, 96), 20)
        for x in range(96):
            for y in range(96):
                image.putpixel((x, y), (x * (index + 2) + y * (7 - index) * 3) % 256)
        image.save(base / f"washer_a{index}.png")
    PIL.open(base / "washer_a0.png").save(base / "washer_copy.png")
    near = PIL.open(base / "washer_a0.png").convert("L")
    near.putpixel((0, 0), 255)
    near.save(base / "washer_near.png")
    result = {r["image"]: r for r in protocol.analyze(base, max_hamming=4)}
    assert (
        result["washer_a0.png"]["group_id"]
        == result["washer_copy.png"]["group_id"]
        == result["washer_near.png"]["group_id"]
    )
    assert "exact" in result["washer_copy.png"]["evidence"]
    assert result["washer_a1.png"]["group_id"] != result["washer_a0.png"]["group_id"]


def test_provenance_merges_images_the_provider_says_share_a_source(tmp_path):
    PIL = pytest.importorskip("PIL.Image")
    base = tmp_path / "imgs"
    base.mkdir()
    for index in range(2):
        image = PIL.new("L", (96, 96))
        for x in range(96):
            for y in range(96):
                image.putpixel((x, y), (x * (index * 5 + 2) ^ y * (index * 3 + 1)) % 256)
        image.save(base / f"nut_{index}.png")
    free = {r["image"]: r["group_id"] for r in protocol.analyze(base, max_hamming=0)}
    assert free["nut_0.png"] != free["nut_1.png"]
    merged = {
        r["image"]: r["group_id"]
        for r in protocol.analyze(base, max_hamming=0, provenance={"nut_0.png": "render-7", "nut_1.png": "render-7"})
    }
    assert merged["nut_0.png"] == merged["nut_1.png"]


def test_analyze_reads_classes_from_the_edge_impulse_label_file_not_the_numeric_file_name(tmp_path):
    PIL = pytest.importorskip("PIL.Image")
    base = tmp_path / "ei"
    (base / "training").mkdir(parents=True)
    files = []
    for index, label in enumerate(("bolt", "washer")):
        image = PIL.new("L", (96, 96))
        for x in range(96):
            for y in range(96):
                image.putpixel((x, y), (x * (index + 3) + y * (index * 5 + 1)) % 256)
        image.save(base / "training" / f"{index + 1}.png")
        files.append(
            {
                "path": f"training/{index + 1}.png",
                "name": str(index + 1),
                "category": "training",
                "boundingBoxes": [{"label": label, "x": 1, "y": 1, "width": 5, "height": 5}],
            }
        )
    (base / "bounding_boxes.labels").write_text(json.dumps({"version": 1, "files": files}))
    rows = protocol.analyze(base, classes=protocol.labels_from_export(base))
    assert {r["image"]: r["class"] for r in rows} == {"training/1.png": "bolt", "training/2.png": "washer"}
