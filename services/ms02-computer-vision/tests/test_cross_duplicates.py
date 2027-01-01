"""Cross-dataset duplicate detection reads fingerprints only and reports pairs with their distance."""

import importlib.util
import sys
from pathlib import Path

SPEC = importlib.util.spec_from_file_location(
    "cross_duplicates", Path(__file__).parents[1] / "tools" / "cross_duplicates.py"
)
cd = importlib.util.module_from_spec(SPEC)
sys.modules["cross_duplicates"] = cd
SPEC.loader.exec_module(cd)


def row(image, sha, dhash, group="g", evidence="single"):
    return {
        "image": image,
        "sha256": sha,
        "dhash": f"{dhash:016x}",
        "group_id": group,
        "group_size": 1,
        "evidence": evidence,
    }


A = [row("a/1.png", "s1", 0b1010), row("a/2.png", "s2", 0xFFFF0000FFFF0000), row("a/3.png", "s9", 0xF0F0F0F0F0F0F0F0, "gx", "exact")]  # noqa: E501
B = [row("b/1.png", "s1", 0b1010), row("b/2.png", "sz", 0xFFFF0000FFFF0007), row("b/3.png", "s7", 0x123456789ABCDEF0)]


def test_exact_and_near_pairs_are_found_and_unrelated_images_are_not():
    pairs = cd.compare(A, B, 6)
    by = {(p["left"], p["right"]): p for p in pairs}
    assert by[("a/1.png", "b/1.png")]["exact"] is True
    assert by[("a/2.png", "b/2.png")]["exact"] is False and by[("a/2.png", "b/2.png")]["dhash_distance"] == 3
    assert not any(p["right"] == "b/3.png" for p in pairs)


def test_threshold_controls_near_matches():
    assert not any(p["right"] == "b/2.png" for p in cd.compare(A, B, 2))


def test_report_has_per_source_summary_and_pair_counts():
    report = cd.cross_report({"a": A, "b": B}, 6)
    assert report["sources"]["a"]["exact_duplicate_rows"] == 1 and report["sources"]["b"]["images"] == 3
    assert report["between"]["a|b"] == {"pairs": 2, "exact": 1}
    assert {p["left_source"] for p in report["pairs"]} == {"a"}


def test_cli_exits_non_zero_when_sources_overlap_and_refuses_a_single_source(tmp_path, monkeypatch):
    import csv

    paths = {}
    for name, rows in (("a", A), ("b", B)):
        paths[name] = tmp_path / f"{name}.csv"
        with paths[name].open("w", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    out = tmp_path / "out.csv"
    monkeypatch.setattr(
        sys, "argv", ["x", "--groups", f"a={paths['a']}", "--groups", f"b={paths['b']}", "--out", str(out)]
    )
    assert cd.main() == 1 and out.read_text().count("\n") == 3
    monkeypatch.setattr(sys, "argv", ["x", "--groups", f"a={paths['a']}", "--out", str(out)])
    assert cd.main() == 2


def test_pixel_confirmation_keeps_a_mirrored_copy_and_rejects_a_look_alike(tmp_path):
    import random

    import pytest

    image = pytest.importorskip("PIL.Image")
    rng = random.Random(4)
    base = image.new("L", (80, 60))
    base.putdata([rng.randrange(256) for _ in range(80 * 60)])
    base.save(tmp_path / "a.png")
    base.transpose(image.Transpose.FLIP_LEFT_RIGHT).save(tmp_path / "mirror.png")
    other = image.new("L", (80, 60))
    other.putdata([rng.randrange(256) for _ in range(80 * 60)])
    other.save(tmp_path / "other.png")
    pairs = [{"left_source": "x", "right_source": "y", "left": "a.png", "right": "mirror.png", "exact": False},
             {"left_source": "x", "right_source": "y", "left": "a.png", "right": "other.png", "exact": False},
             {"left_source": "x", "right_source": "y", "left": "a.png", "right": "a.png", "exact": True}]  # fmt: skip
    cd.confirm(pairs, {"x": tmp_path, "y": tmp_path}, 0.9)
    assert [p["confirmed"] for p in pairs] == [True, False, True]
    assert pairs[0]["ncc"] > 0.99 and pairs[1]["ncc"] < 0.5


def test_invariant_hash_column_is_preferred_when_both_sides_have_it():
    left = [{**row("l.png", "s1", 0xFFFF), "dhash_inv": f"{0:016x}"}]
    right = [{**row("r.png", "s2", 0x0), "dhash_inv": f"{1:016x}"}]
    assert cd.compare(left, right, 1)[0]["dhash_distance"] == 1
    assert cd.compare([row("l.png", "s1", 0xFFFF)], right, 1) == [], "a side without it falls back to the plain hash"
