"""The relevance index lists usable, quarantined and blocked images and never selects a blocked source."""

import importlib.util
import json
import struct
import sys
import zlib
from pathlib import Path

SPEC = importlib.util.spec_from_file_location(
    "relevance_index", Path(__file__).parents[1] / "tools" / "relevance_index.py"
)
ri = importlib.util.module_from_spec(SPEC)
sys.modules["relevance_index"] = ri
SPEC.loader.exec_module(ri)


def png(path):
    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    path.parent.mkdir(parents=True, exist_ok=True)
    raw = (b"\x00" + b"\x10\x20\x30" * 8) * 8
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 8, 8, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))  # fmt: skip


def source(root):
    for name, label in (("a.png", "3 0.5 0.5 0.2 0.2\n"), ("b.png", "1 0.3 0.3 0.1 0.1\n2 0.6 0.6 0.1 0.1\n")):
        png(root / "images" / name)
        (root / "labels").mkdir(exist_ok=True)
        (root / "labels" / (Path(name).stem + ".txt")).write_text(label)
    png(root / "quarantine" / "images" / "q.png")
    (root / "quarantine.csv").write_text("image,reason\nq.png,ambiguous class undefined\n")
    return root


def test_status_reason_classes_and_single_object_are_recorded(tmp_path):
    rows = ri.index_source("mendeley_bolts", source(tmp_path), "GO", {"a.png": "g1"})
    by = {r["image"]: r for r in rows}
    assert by["a.png"]["status"] == "usable" and by["a.png"]["classes"] == "Washer:1" and by["a.png"]["single_object"]
    assert by["a.png"]["group_id"] == "g1" and by["b.png"]["classes"] == "Nut:1;Screw:1"
    assert not by["b.png"]["single_object"]
    assert by["q.png"]["status"] == "quarantined" and "ambiguous" in by["q.png"]["reason"]


def test_a_no_go_or_hold_source_is_listed_but_never_usable(tmp_path):
    for decision in ("NO_GO", "HOLD"):
        rows = ri.index_source("zenodo_mechanical_parts", source(tmp_path / decision), decision, {})
        assert {r["status"] for r in rows if r["image"] != "q.png"} == {"blocked_source"}
        summary = ri.summarise(rows)
        washer = summary["per_class"]["Washer"]
        assert washer["usable_images"] == 0 and washer["blocked_images"] == 1


def test_the_summary_counts_images_per_class_and_source_and_leaves_anomaly_folders_alone(tmp_path):
    rows = ri.index_source("mendeley_bolts", source(tmp_path / "s"), "GO", {})
    csv_rows = [{**r, "single_object": str(r["single_object"])} for r in rows]
    summary = ri.summarise(csv_rows, {"bottle": 3})
    assert summary["per_class"]["Washer"] == {"usable_images": 1, "single_object_usable": 1,
                                              "by_source": {"mendeley_bolts": 1}, "blocked_images": 0}  # fmt: skip
    assert summary["per_source_status"]["mendeley_bolts"] == {"quarantined": 1, "usable": 2}
    assert summary["anomaly_datasets_untouched"] == {"bottle": 3}
    (tmp_path / "ad" / "screw").mkdir(parents=True)
    png(tmp_path / "ad" / "screw" / "x.png")
    assert ri.anomaly_counts(tmp_path / "ad") == {"screw": 1}
    json.dumps(summary)
