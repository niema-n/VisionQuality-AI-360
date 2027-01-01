"""The simulation pack takes only authorised, pure, independent images and says everywhere that it is a simulation."""

import csv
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


sp, wc = load("simulation_pack"), load("webcam_collection")


def png(path, seed):
    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    raw = (b"\x00" + bytes((seed + x) % 256 for x in range(16)) * 3) * 16
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 16, 16, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))  # fmt: skip


def index(tmp_path, per_class=3):
    rows, n = [], 0
    for klass in ("Bolt", "Nut", "Screw", "Washer"):
        for source in ("mendeley_bolts", "roboflow_mechanical_fasteners"):
            if source == "mendeley_bolts" and klass != "Bolt":
                continue
            for _ in range(per_class + 2):
                n += 1
                path = tmp_path / f"i{n}.png"
                png(path, n)
                rows.append({"source": source, "image": path.name, "status": "usable", "decision": "GO",
                             "classes": f"{klass}:1", "group_id": f"{source}-g{n}",
                             "path": path.as_posix()})  # fmt: skip
    extras = (
        {"source": "zenodo_mechanical_parts", "status": "blocked_source", "decision": "NO_GO"},
        {"source": "mendeley_bolts", "status": "quarantined", "decision": "GO"},
        {"source": "mvtec_screws", "status": "usable", "decision": "GO", "classes": "Nut:2;Screw:3"},
    )
    for extra in extras:
        n += 1
        path = tmp_path / f"x{n}.png"
        png(path, n)
        base = {"image": path.name, "classes": "Washer:1", "group_id": f"x{n}", "path": path.as_posix()}
        rows.append(base | extra)
    file = tmp_path / "relevance_index.csv"
    with file.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]) + ["x"], restval="")
        writer.writeheader()
        writer.writerows(rows)
    return file


def test_the_pack_has_per_class_images_from_admitted_pure_independent_rows_and_says_simulation(tmp_path):
    manifest = sp.build(index(tmp_path), tmp_path / "pack", per_class=3, seed=1)
    images = manifest["images"]
    assert len(images) == 12 and manifest["simulation"] is True and "SIMULATION" in manifest["notice"]
    assert {i["expected_class"] for i in images} == {"Bolt", "Nut", "Screw", "Washer"}
    assert all(i["file"].startswith("SIM-") for i in images) and all(i["decision"] == "GO" for i in images)
    assert not any(i["source"] in {"zenodo_mechanical_parts", "mvtec_screws"} for i in images), "blocked, mixed or held"
    assert len({i["group_id"] for i in images}) == 12
    assert set(manifest["per_class_sources"]["Bolt"]) == {"mendeley_bolts", "roboflow_mechanical_fasteners"}
    saved = json.loads((tmp_path / "pack" / "simulation_pack.json").read_text(encoding="utf-8"))
    assert saved["not_for"] and (tmp_path / "pack" / "README_SIMULATION.txt").read_text().startswith("SIMULATION")
    for item in images:
        assert sp.hashlib.sha256((tmp_path / "pack" / item["file"]).read_bytes()).hexdigest() == item["sha256"]


def test_the_selection_is_deterministic_and_refuses_a_shortage_or_an_existing_folder(tmp_path):
    file = index(tmp_path)
    first = sp.build(file, tmp_path / "a", per_class=3, seed=5)
    again = sp.build(file, tmp_path / "b", per_class=3, seed=5)
    assert [i["original_image"] for i in first["images"]] == [i["original_image"] for i in again["images"]]
    with pytest.raises(sp.PackError, match="needed"):
        sp.build(file, tmp_path / "c", per_class=9)
    with pytest.raises(FileExistsError):
        sp.build(file, tmp_path / "a", per_class=3)


def test_simulation_ids_are_treated_like_the_pilot_by_the_webcam_tools():
    rows = [{"image": "a.png", "part_id": "SIM-001", "session_id": "X"},
            {"image": "b.png", "part_id": "", "session_id": "TECH-S01"},
            {"image": "c.png", "part_id": "BOLT-001", "session_id": "TR-S01"}]  # fmt: skip
    assert [r["image"] for r in wc.pilot_exclusions(rows)] == ["a.png", "b.png"]
    plan = [{"part_id": "BOLT-001", "class": "Bolt", "planned_split": "train", "session_id": "TR-S01"}]
    assert "not in the capture plan" in " ".join(wc.validate_plan(rows[:1], plan))
