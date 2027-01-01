"""The webcam capture manifest rules protect the independence of the real-image evaluation set."""

import csv
import importlib.util
import struct
import sys
import zlib
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location(
    "webcam_collection", Path(__file__).parents[1] / "tools" / "webcam_collection.py"
)
wc = importlib.util.module_from_spec(SPEC)
sys.modules["webcam_collection"] = wc
SPEC.loader.exec_module(wc)


def png(path, width=1280, height=720, seed=0):
    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    row = b"\x00" + bytes((seed + x) % 256 for x in range(width)) * 3
    raw = row * height
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def build(tmp_path, specs):
    """specs: (name, scene, part, burst, session) -> images and manifest rows."""
    rows = []
    for index, (name, scene, part, burst, session) in enumerate(specs):
        png(tmp_path / name, seed=index * 7)
        rows.append(
            {
                "image": name,
                "sha256": wc.hashlib.sha256((tmp_path / name).read_bytes()).hexdigest(),
                "part_id": part,
                "burst_id": burst,
                "session_id": session,
                "lot_id": "lot1",
                "capture_utc": "2026-12-22T09:00:00Z",
                "operator": "op1",
                "camera_id": "cam1",
                "resolution": "1280x720",
                "exposure_ms": "10",
                "white_balance_k": "5000",
                "focus_locked": "yes",
                "lighting": "diffuse",
                "background": "matte grey",
                "scale_target_outside_boxes": "yes",
                "scene_type": scene,
                "classes_present": "",
                "consent_ref": "C-1",
                "notes": "",
            }
        )
    return rows


GOOD = [
    ("a.png", "multi", "p1", "b1", "s1"),
    ("b.png", "clutter", "p2", "b2", "s1"),
    ("c.png", "empty", "", "b3", "s2"),
    ("d.png", "single", "p3", "b4", "s2"),
    ("e.png", "multi", "p4", "b5", "s3"),
    ("f.png", "occlusion", "p5", "b6", "s3"),
    ("g.png", "multi", "p6", "b7", "s4"),
    ("h.png", "multi", "p7", "b8", "s4"),
    ("i.png", "multi", "p8", "b9", "s5"),
    ("j.png", "multi", "p9", "b10", "s5"),
]


def test_template_lists_every_required_provenance_field(tmp_path):
    out = tmp_path / "t.csv"
    sys.argv = ["x", "template", "--out", str(out)]
    assert wc.main() == 0
    assert next(csv.reader(out.open())) == wc.FIELDS
    assert {"part_id", "burst_id", "session_id", "camera_id", "exposure_ms", "consent_ref"} <= set(wc.FIELDS)


def test_a_complete_manifest_with_a_good_scene_mix_validates(tmp_path):
    report = wc.validate(build(tmp_path, GOOD), tmp_path)
    assert report["ok"], report["problems"]


def test_validation_flags_changed_missing_duplicate_and_low_resolution_files(tmp_path):
    rows = build(tmp_path, GOOD)
    (tmp_path / "a.png").write_bytes((tmp_path / "a.png").read_bytes() + b"x")
    (tmp_path / "b.png").unlink()
    png(tmp_path / "c.png", 640, 480)
    rows[2]["sha256"] = wc.hashlib.sha256((tmp_path / "c.png").read_bytes()).hexdigest()
    (tmp_path / "e.png").write_bytes((tmp_path / "d.png").read_bytes())
    rows[4]["sha256"] = rows[3]["sha256"]
    text = " | ".join(wc.validate(rows, tmp_path)["problems"])
    assert "a.png: sha256 differs" in text and "b.png: file not found" in text
    assert "c.png: 640x480" in text and "e.png: byte-identical to d.png" in text


def test_validation_requires_provenance_fields_and_the_scene_mix(tmp_path):
    rows = build(tmp_path, [("a.png", "single", "p1", "b1", "s1"), ("b.png", "single", "p2", "b2", "s1")])
    rows[0]["camera_id"] = ""
    rows[1]["scene_type"] = "weird"
    text = " | ".join(wc.validate(rows, tmp_path)["problems"])
    assert "empty required field camera_id" in text and "scene_type must be one of" in text
    assert "empty controls are 0%" in text and "multi-object scenes are 0%" in text


def test_parts_bursts_and_sessions_share_one_group_across_the_chain():
    rows = [
        {"image": "1", "part_id": "p1", "burst_id": "b1", "session_id": "s1"},
        {"image": "2", "part_id": "p1", "burst_id": "b2", "session_id": "s2"},  # same part as 1
        {"image": "3", "part_id": "p9", "burst_id": "b2", "session_id": "s3"},  # same burst as 2
        {"image": "4", "part_id": "p5", "burst_id": "b5", "session_id": "s4"},
    ]  # unrelated
    by = {r["image"]: r["source_group"] for r in wc.groups(rows)}
    assert by["1"] == by["2"] == by["3"] and by["4"] != by["1"]


def test_the_provenance_output_feeds_the_split_tool(tmp_path):
    rows = build(tmp_path, GOOD)
    provenance = {r["image"]: r["source_group"] for r in wc.groups(rows)}
    assert len(set(provenance.values())) < len(provenance), "sessions merge images"
    assert provenance["a.png"] == provenance["b.png"], "same session s1"
    with pytest.raises(wc.ManifestError):
        wc.read_manifest(tmp_path / "missing_columns.csv") if (tmp_path / "missing_columns.csv").write_text(
            "image\n"
        ) else None


def test_init_measures_hash_size_time_and_groups_shots_into_bursts(tmp_path):
    import os

    for index, name in enumerate(["a.png", "b.png", "c.png"]):
        png(tmp_path / name, seed=index * 5)
    base = 1_800_000_000
    for name, offset in (("a.png", 0), ("b.png", 2), ("c.png", 60)):
        os.utime(tmp_path / name, (base + offset, base + offset))
    constants = {
        k: "x" for k in ("session_id", "lot_id", "operator", "camera_id", "lighting", "background", "consent_ref")
    }
    constants |= {"session_id": "S1", "exposure_ms": "10", "white_balance_k": "5000", "focus_locked": "yes",
                  "scale_target_outside_boxes": "yes"}  # fmt: skip
    rows = wc.init_manifest(tmp_path, constants)
    assert [r["burst_id"] for r in rows] == ["S1-b001", "S1-b001", "S1-b002"]
    assert rows[0]["resolution"] == "1280x720" and rows[0]["capture_utc"].endswith("Z")
    assert rows[0]["sha256"] == wc.hashlib.sha256((tmp_path / "a.png").read_bytes()).hexdigest()
    assert rows[0]["part_id"] == "" and rows[0]["scene_type"] == ""
    report = wc.validate(rows, tmp_path)
    assert not report["ok"] and any("scene_type" in p for p in report["problems"])


def test_cvat_gate_refuses_an_invalid_manifest_and_returns_validated_images_in_order(tmp_path):
    spec = importlib.util.spec_from_file_location(
        "cvat_webcam_setup", Path(wc.__file__).parent / "cvat_webcam_setup.py"
    )
    cvat = importlib.util.module_from_spec(spec)
    sys.modules["cvat_webcam_setup"] = cvat
    spec.loader.exec_module(cvat)
    rows = build(tmp_path, GOOD)
    manifest = tmp_path / "m.csv"
    with manifest.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=wc.FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    assert [p.name for p in cvat.gate(manifest, tmp_path)] == [r["image"] for r in rows]
    rows[0]["camera_id"] = ""
    with manifest.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=wc.FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    with pytest.raises(SystemExit, match="does not validate"):
        cvat.gate(manifest, tmp_path)


def test_plan_assigns_whole_parts_to_splits_and_sessions_never_mix_splits():
    plan = wc.make_plan(40, (0.5, 0.25, 0.25), 12, 7)
    assert len(plan) == 160 and len({p["part_id"] for p in plan}) == 160
    per = {(p["planned_split"], p["class"]) for p in plan}
    assert len(per) == 12, "every class is present in every split"
    sessions = {}
    for p in plan:
        sessions.setdefault(p["session_id"], set()).add(p["planned_split"])
    assert all(len(v) == 1 for v in sessions.values())
    counts = {
        s: sum(1 for p in plan if p["planned_split"] == s and p["class"] == "Bolt") for s in ("train", "valid", "test")
    }
    assert counts == {"train": 20, "valid": 10, "test": 10}
    assert wc.make_plan(40, (0.5, 0.25, 0.25), 12, 7) == plan


def test_plan_refuses_impossible_sizes_and_bad_ratios():
    with pytest.raises(wc.ManifestError):
        wc.make_plan(2, (0.5, 0.25, 0.25), 4, 1)
    with pytest.raises(wc.ManifestError):
        wc.make_plan(40, (0.9, 0.2, 0.2), 4, 1)


def test_captures_that_leave_the_plan_are_reported():
    plan = [{"part_id": "BOLT-001", "class": "Bolt", "planned_split": "train", "session_id": "TR-S01"},
            {"part_id": "BOLT-002", "class": "Bolt", "planned_split": "test", "session_id": "TE-S01"}]  # fmt: skip
    rows = [{"image": "a.png", "part_id": "BOLT-001", "session_id": "TR-S01"},
            {"image": "b.png", "part_id": "BOLT-002", "session_id": "TR-S01"},
            {"image": "c.png", "part_id": "NUT-009", "session_id": "TE-S01"},
            {"image": "d.png", "part_id": "BOLT-001", "session_id": "XX-S99"}]  # fmt: skip
    text = " | ".join(wc.validate_plan(rows, plan))
    assert "b.png: part BOLT-002 (test) captured in a train session" in text
    assert (
        "c.png: part NUT-009 is not in the capture plan" in text
        and "d.png: session XX-S99 is not in the capture plan" in text
    )
    assert "a.png" not in text


def test_pilot_plan_has_ten_parts_per_class_and_shares_nothing_with_the_final_plan():
    pilot, final = wc.make_pilot_plan(), wc.make_plan(150, (0.5, 0.2, 0.3), 12, 42)
    assert len(pilot) == 40 and {p["planned_split"] for p in pilot} == {"pilot"}
    assert all(sum(p["class"] == c for p in pilot) == 10 for c in wc.CLASSES)
    assert not {p["part_id"] for p in pilot} & {p["part_id"] for p in final}
    assert not {p["session_id"] for p in pilot} & {p["session_id"] for p in final}
    assert wc.make_pilot_plan() == pilot, "deterministic"
    with pytest.raises(wc.ManifestError):
        wc.make_pilot_plan(0)


def test_pilot_captures_cannot_pass_as_final_captures_and_are_listed_for_exclusion():
    pilot, final = wc.make_pilot_plan(1), wc.make_plan(40, (0.5, 0.25, 0.25), 12, 7)
    rows = [{"image": "p.png", "part_id": pilot[0]["part_id"], "session_id": pilot[0]["session_id"]},
            {"image": "f.png", "part_id": final[0]["part_id"], "session_id": final[0]["session_id"]}]  # fmt: skip
    assert wc.validate_plan(rows[:1], pilot) == []
    assert "not in the capture plan" in " ".join(wc.validate_plan(rows, final))
    assert [r["image"] for r in wc.pilot_exclusions(rows)] == ["p.png"]


def test_pilot_coverage_names_the_classes_with_parts_not_yet_captured():
    plan = wc.make_pilot_plan(2)
    rows = [{"part_id": p["part_id"]} for p in plan if p["class"] != "Washer"]
    assert wc.pilot_coverage(rows, plan) == {"planned": 8, "captured": 6, "missing_per_class": {"Washer": 2}}


def test_pilot_kit_writes_the_sheet_log_folders_and_commands_and_refuses_a_non_pilot_plan(tmp_path):
    plan = wc.make_pilot_plan()
    summary = wc.pilot_kit(plan, tmp_path / "kit")
    assert summary == {"parts": 40, "sessions": 4, "per_class": {"Bolt": 10, "Nut": 10, "Screw": 10, "Washer": 10}}
    sheet = list(csv.DictReader((tmp_path / "kit" / "part_sheet.csv").open(encoding="utf-8")))
    assert len(sheet) == 40 and {r["captured"] for r in sheet} == {"no"}
    folders = sorted(p.name for p in (tmp_path / "kit" / "captures").iterdir())
    assert folders == ["PILOT-S01", "PILOT-S02", "PILOT-S03", "PILOT-S04"]
    text = (tmp_path / "kit" / "session_commands.txt").read_text(encoding="utf-8")
    assert text.count("webcam_collection.py init") == 4 and "cvat_webcam_setup.py --pilot" in text
    assert (tmp_path / "kit" / "part_sheet.md").read_text(encoding="utf-8").count("| [ ] |") == 40
    with pytest.raises(wc.ManifestError):
        wc.pilot_kit(wc.make_plan(40, (0.5, 0.25, 0.25), 12, 7), tmp_path / "other")
    with pytest.raises(FileExistsError):
        wc.pilot_kit(plan, tmp_path / "kit")


def test_pilot_report_computes_coverage_effort_and_readiness():
    plan = wc.make_pilot_plan(2)
    rows = [{"part_id": p["part_id"], "scene_type": "single"} for p in plan if p["class"] != "Washer" for _ in range(3)]
    log = [{"part_id": p["part_id"], "capture_minutes": "4", "annotator1_minutes": "2", "annotator2_minutes": "3",
            "disputed": "1" if p["part_id"].endswith("01") else "0"} for p in plan]  # fmt: skip
    report = wc.pilot_report(plan, rows, log)
    assert report["parts_captured"] == 6 and report["missing_per_class"] == {"Washer": 2} and not report["exit_ready"]
    assert report["images_per_part_min"] == 3 and report["minutes_per_part"]["capture"] == 4.0
    assert report["disputed_boxes"] == 4
    full = [{"part_id": p["part_id"], "scene_type": "multi"} for p in plan]
    assert wc.pilot_report(plan, full, log)["exit_ready"]
    assert not wc.pilot_report(plan, full, [{**log[0], "capture_minutes": ""}] + log[1:])["exit_ready"]


def test_cvat_proposals_become_auto_rectangles_with_the_part_attributes_and_review_is_measured():
    import cvat_webcam_setup as cws

    shot = {"image": "a.jpg", "class": "Bolt", "part_id": "PILOT-BOLT-01", "width": 1000, "height": 500,
            "box": (0.1, 0.2, 0.5, 0.6)}  # fmt: skip
    nothing = {"image": "b.jpg", "class": "", "part_id": "", "width": 10, "height": 10, "box": None}
    xml = cws.proposal_xml([shot, nothing])
    assert 'source="auto"' in xml and 'label="Bolt"' in xml
    assert 'xtl="100.00" ytl="100.00" xbr="500.00" ybr="300.00"' in xml
    assert xml.count("<box") == 1 and "PILOT-BOLT-01" in xml and '<attribute name="review">drawn' in xml
    same = (0.1, 0.1, 0.5, 0.5)
    proposals = dict.fromkeys("abcde", same)
    final = {"a": [same], "b": [(0.13, 0.1, 0.5, 0.5)], "c": [(0.2, 0.1, 0.6, 0.5)], "d": [(0.7, 0.7, 0.9, 0.9)],
             "e": [], "f": [(0.3, 0.3, 0.4, 0.4)]}  # fmt: skip
    report = cws.compare_proposals(proposals, final)
    assert (report["unchanged"], report["adjusted"], report["redrawn"], report["rejected"]) == (1, 1, 1, 2)
    assert report["added"] == 2 and report["accepted_share"] == 0.4 and report["proposals"] == 5
