"""The spot check is blind, stratified, one image per pixel group, traceable, and scored against a signed tolerance."""

import csv
import importlib.util
import json
import struct
import sys
import zlib
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location(
    "bolt_screw_review", Path(__file__).parents[1] / "tools" / "bolt_screw_review.py"
)
bs = importlib.util.module_from_spec(SPEC)
sys.modules["bolt_screw_review"] = bs
SPEC.loader.exec_module(bs)


def png(path, size=40, seed=0):
    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    raw = (b"\x00" + bytes((seed + x) % 256 for x in range(size)) * 3) * size
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))  # fmt: skip


@pytest.fixture
def source(tmp_path):
    root = tmp_path / "src"
    (root / "images").mkdir(parents=True)
    (root / "labels").mkdir()
    prov, groups = [], []
    for i in range(120):
        klass, split = (0, "train") if i % 2 == 0 else (2, "valid" if i % 10 == 1 else "train")
        name = f"photo_{i}_jpg.rf.h{i}.png"
        png(root / "images" / name, seed=i)
        side = 0.05 + 0.002 * i
        (root / "labels" / f"photo_{i}_jpg.rf.h{i}.txt").write_text(f"{klass} 0.5 0.5 {side:.3f} {side:.3f}\n")
        prov.append(f"{name},photo_{i}_jpg,{split}")
        groups.append(f"{name},x,{i:064x},0,g{i // 3},3,single")  # three images per pixel group
    (root / "provenance.csv").write_text("image,source_group,original_split\n" + "\n".join(prov) + "\n")
    header = "image,class,sha256,dhash,group_id,group_size,evidence\n"
    (tmp_path / "groups.csv").write_text(header + "\n".join(groups) + "\n")
    return root, tmp_path / "groups.csv"


def test_selection_is_stratified_one_per_group_blind_and_deterministic(source, tmp_path):
    root, groups = source
    rows = bs.select(root, groups, tmp_path / "out", per_class=10, seed=7)
    assert len(rows) == 20 and sum(r["original_class"] == "Bolt" for r in rows) == 10
    assert len({r["group_id"] for r in rows}) == 20, "no two images of one pixel group"
    assert {r["size_tertile"] for r in rows if r["original_class"] == "Bolt"} == {"small", "medium", "large"}
    assert all(r["review_image"].startswith("SC-") for r in rows)
    names = [p.name.lower() for p in (tmp_path / "out" / "images").iterdir()]
    assert not any(word in name for name in names for word in ("bolt", "screw", "photo"))
    again = bs.select(root, groups, tmp_path / "out2", per_class=10, seed=7)
    assert [r["source_image"] for r in again] == [r["source_image"] for r in rows]
    with pytest.raises(FileExistsError):
        bs.select(root, groups, tmp_path / "out", per_class=10)


def test_manifest_traces_every_review_image_to_its_original_annotation(source, tmp_path):
    root, groups = source
    rows = bs.select(root, groups, tmp_path / "out", per_class=5, seed=1)
    saved = list(csv.DictReader((tmp_path / "out" / "review_manifest.csv").open(encoding="utf-8")))
    assert len(saved) == 10
    for row in saved:
        image = root / "images" / row["source_image"]
        assert bs.sha256(image) == row["source_sha256"]
        assert bs.sha256(root / "labels" / (Path(row["source_image"]).stem + ".txt")) == row["label_sha256"]
        assert (tmp_path / "out" / "images" / row["review_image"]).read_bytes() == image.read_bytes()
        assert row["original_yolo_line"].split()[0] in {"0", "2"}
    assert rows[0]["xtl"] < rows[0]["xbr"]


def test_the_cvat_preload_is_neutral_and_the_guide_forbids_looking_at_the_source():
    row = {"review_image": "SC-001.png", "width": 40, "height": 40, "xtl": 1, "ytl": 2, "xbr": 3, "ybr": 4}
    xml = bs.annotation_xml([row])
    assert 'label="fastener"' in xml and "bolt" not in xml.lower() and "screw" not in xml.lower()
    assert "Do not open project 17" in bs.GUIDE


def test_quotas_follow_the_stratum_sizes_and_never_exceed_them():
    quota = bs.allocate({("a", "x"): 50, ("a", "y"): 5, ("b", "x"): 40, ("b", "y"): 1}, 30)
    assert sum(quota.values()) == 30 and quota[("b", "y")] <= 1 and quota[("a", "x")] >= quota[("a", "y")]


def manifest(n_bolt=30, n_screw=30):
    rows = [{"review_image": f"B{i}", "original_class": "Bolt"} for i in range(n_bolt)]
    return rows + [{"review_image": f"S{i}", "original_class": "Screw"} for i in range(n_screw)]


def reviewers(manifest_rows, bolt_wrong=0, screw_wrong=0, undecided=0):
    one = {}
    for row in manifest_rows:
        one[row["review_image"]] = row["original_class"].lower()
    for r in [r for r in manifest_rows if r["original_class"] == "Bolt"][:bolt_wrong]:
        one[r["review_image"]] = "screw"
    for r in [r for r in manifest_rows if r["original_class"] == "Screw"][:screw_wrong]:
        one[r["review_image"]] = "unclear"
    for r in manifest_rows[:undecided]:
        one[r["review_image"]] = "undecided"
    return {1: dict(one), 2: dict(one)}


def test_score_passes_within_tolerance_and_fails_beyond_it_and_waits_for_undecided_boxes():
    rows = manifest()
    ok = bs.score(rows, reviewers(rows, bolt_wrong=3, screw_wrong=0))
    assert ok["verdict"].startswith("PASS") and ok["classes"]["bolt"]["agree"] == 27
    assert ok["classes"]["bolt"]["wilson95"][0] > 0.7 and ok["inter_reviewer_agreement"] == 1.0
    bad = bs.score(rows, reviewers(rows, bolt_wrong=4))
    assert bad["verdict"].startswith("FAIL") and bad["classes"]["bolt"]["decided_as"]["screw"] == 4
    assert bs.score(rows, reviewers(rows, undecided=2))["verdict"].startswith("PENDING")


def test_reviewers_who_differ_count_as_split_and_therefore_as_disagreement():
    rows = manifest()
    pair = reviewers(rows)
    pair[2]["B0"] = "screw"
    report = bs.score(rows, pair)
    assert report["classes"]["bolt"]["decided_as"].get("split") == 1 and report["inter_reviewer_agreement"] < 1


def test_an_ai_proposal_is_preloaded_escaped_and_the_file_must_say_it_is_not_human(tmp_path):
    row = {"review_image": "SC-001.jpg", "width": 40, "height": 40, "xtl": 1, "ytl": 2, "xbr": 3, "ybr": 4}
    xml = bs.annotation_xml([row], {"SC-001.jpg": {"decision": "screw", "cue": "none", "note": "a < b & c"}})
    assert '<attribute name="decision">screw</attribute>' in xml and "a &lt; b &amp; c" in xml
    assert '<attribute name="decision">undecided</attribute>' in bs.annotation_xml([row])
    good = tmp_path / "ai.json"
    ok = {"validation": "AI proposal, NOT a human validation", "images": [{"file": "SC-001.jpg"}]}
    good.write_text(json.dumps(ok))
    assert "SC-001.jpg" in bs.load_proposals(good)
    good.write_text(json.dumps({"validation": "validated", "images": []}))
    with pytest.raises(ValueError, match="not a human validation"):
        bs.load_proposals(good)


def test_the_comparison_prioritises_disagreements_unclear_and_weak_agreements():
    manifest = [{"review_image": f"S{i}", "original_class": c, "size_tertile": "small", "source_image": f"s{i}"}
                for i, c in enumerate(["Bolt", "Bolt", "Screw", "Screw", "Screw", "Bolt"])]  # fmt: skip
    ai = {"S0": ("screw", "high"), "S1": ("screw", "low"), "S2": ("screw", "high"), "S3": ("screw", "low"),
          "S4": ("unclear", "low"), "S5": ("bolt", "high")}  # fmt: skip
    proposals = {k: {"decision": d, "cue": "none", "confidence": c, "note": ""} for k, (d, c) in ai.items()}
    report = bs.compare_ai(manifest, proposals)
    assert [(r["image"], r["priority"]) for r in report["queue"]] == [("S0", 1), ("S4", 1), ("S1", 2), ("S3", 3)]
    assert report["priority_counts"] == {1: 2, 2: 1, 3: 1} and report["needs_human"] == 4
    bolt = report["per_original_class"]["bolt"]
    assert bolt["boxes"] == 3 and bolt["agree"] == 1 and bolt["decided_as"] == {"screw": 2, "bolt": 1}


def test_rule_3_v2_is_adopted_v1_is_kept_verbatim_as_superseded():
    document = json.loads((Path(bs.HERE) / "taxonomy_rules.json").read_text(encoding="utf-8"))
    rules = document["versions"]
    assert document["adopted"] == "v2" and rules["v2"]["status"] == "adopted" and rules["v1"]["status"] == "superseded"
    assert "adopted_by" in rules["v2"] and rules["v1"]["superseded_by"] == "v2"
    assert rules["v1"]["rule_3"].split("**Bolt**")[0].strip() in bs.GUIDE, "v1 is the text of the historical guide"
    guide = bs.guide_for()
    assert (
        guide == bs.guide_for("v2") and "ADOPTED" in guide and "even when it is threaded over its whole length" in guide
    )
    assert "Rules 1 and 2 still come first" in guide and "fully threaded hex-head part alone" not in guide
    assert "not a universal mechanical definition" in guide and guide.count("\n4. ") == 1
    assert bs.guide_for("v1") == bs.GUIDE
    with pytest.raises(ValueError):
        bs.guide_for("v9")
    assert "rule 3 v2" in bs.project_name("v2") and bs.project_name("v1") == bs.PROJECT


def test_an_independent_sample_keeps_away_from_the_groups_and_photos_already_reviewed(tmp_path):
    root, groups = tmp_path / "src", tmp_path / "groups.csv"
    (root / "images").mkdir(parents=True)
    (root / "labels").mkdir()
    prov, grp = [], []
    for i in range(80):
        name = f"photo_{i}_jpg.rf.h{i}.png"
        png(root / "images" / name, seed=i)
        (root / "labels" / f"photo_{i}_jpg.rf.h{i}.txt").write_text(
            f"{0 if i % 2 else 2} 0.5 0.5 {0.05 + i / 500:.3f} 0.2\n"
        )
        prov.append(f"{name},photo_{i}_jpg,train")
        grp.append(f"{name},x,{i:064x},0,g{i},1,single")
    (root / "provenance.csv").write_text("image,source_group,original_split\n" + "\n".join(prov) + "\n")
    groups.write_text("image,class,sha256,dhash,group_id,group_size,evidence\n" + "\n".join(grp) + "\n")
    first = bs.select(root, groups, tmp_path / "a", per_class=10, seed=1)
    second = bs.select(
        root, groups, tmp_path / "b", per_class=10, seed=2, exclude=tmp_path / "a" / "review_manifest.csv"
    )
    assert not {r["group_id"] for r in first} & {r["group_id"] for r in second}
    assert not {r["photo"] for r in first} & {r["photo"] for r in second}


def test_the_webcam_guide_carries_the_adopted_rule_and_an_empty_queue_is_fine():
    spec = importlib.util.spec_from_file_location("cvat_webcam_setup", Path(bs.HERE) / "cvat_webcam_setup.py")
    webcam = importlib.util.module_from_spec(spec)
    sys.modules["cvat_webcam_setup"] = webcam
    spec.loader.exec_module(webcam)
    document = json.loads((Path(bs.HERE) / "taxonomy_rules.json").read_text(encoding="utf-8"))
    adopted = document["versions"][document["adopted"]]["rule_3"]
    flat = " ".join(webcam.GUIDE.split())
    assert adopted in flat and "@@RULE3@@" not in webcam.GUIDE and "by designation a Screw but weak" not in flat
    sources = json.loads((Path(bs.HERE) / "external_sources.json").read_text(encoding="utf-8"))["sources"]
    assert "rule 3 v2" in sources["roboflow_mechanical_fasteners"]["notes"]
    manifest = [{"review_image": "A", "original_class": "Bolt", "size_tertile": "small", "source_image": "a"}]
    report = bs.compare_ai(manifest, {"A": {"decision": "bolt", "cue": "none", "confidence": "high", "note": ""}})
    assert report["queue"] == [] and report["needs_human"] == 0
