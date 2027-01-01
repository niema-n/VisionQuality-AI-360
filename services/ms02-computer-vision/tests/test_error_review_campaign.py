# ruff: noqa: E501
import importlib.util
import json
from pathlib import Path

HERE = Path(__file__).resolve().parents[1] / "tools"
spec = importlib.util.spec_from_file_location("erc", HERE / "error_review_campaign.py")
erc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(erc)


def _fixture(tmp_path):
    ds, an = tmp_path / "ds", tmp_path / "an"
    (ds / "valid" / "images").mkdir(parents=True)
    (ds / "valid" / "labels").mkdir(parents=True)
    an.mkdir()
    for i in range(6):
        (ds / "valid" / "images" / f"i{i}.jpg").write_bytes(b"x" * (i + 1))
        (ds / "valid" / "labels" / f"i{i}.txt").write_text("0 0.5 0.5 0.2 0.2\n2 0.1 0.1 0.1 0.1\n")
    (ds / "groups.csv").write_text("image,source,split,group_id\n" + "".join(f"valid/images/i{i}.jpg,src,valid,g{i}\n" for i in range(6)))
    (an / "false_negatives.csv").write_text("image,cls\ni0.jpg,Bolt\ni1.jpg,Screw\n")
    (an / "false_positives.csv").write_text("image,pred\ni2.jpg,Bolt\ni0.jpg,Bolt\n")
    return ds, an


def test_select_hides_model_output_and_separates_reasons(tmp_path):
    ds, an = _fixture(tmp_path)
    rows = erc.select(an, ds, tmp_path / "out", n_fn=5, n_fp=5, n_ctrl=2)
    reasons = {r["source_image"]: r["why_selected"] for r in rows}
    assert reasons["i0.jpg"] == "false_negative" and reasons["i2.jpg"] == "false_positive"
    assert "i1.jpg" not in reasons or reasons["i1.jpg"] == "control_no_error"  # Screw FN is not a Bolt error
    assert all(r["review_image"].startswith("ER-") for r in rows)
    text = (tmp_path / "out" / "review_manifest.csv").read_text()
    assert "conf" not in text.split("\n")[0] and "pred" not in text.split("\n")[0]


def test_select_refuses_non_empty_output(tmp_path):
    ds, an = _fixture(tmp_path)
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "x").write_text("1")
    try:
        erc.select(an, ds, tmp_path / "out")
    except FileExistsError:
        return
    raise AssertionError("must refuse")


def test_xml_preloads_original_boxes_undecided(tmp_path):
    rows = [{"review_image": "ER-001.jpg", "original_boxes_yolo": json.dumps([["0", "0.5", "0.5", "0.2", "0.4"]])}]
    xml = erc.annotation_xml(rows, {"ER-001.jpg": (100, 200)})
    assert 'label="Bolt"' in xml and 'xtl="40.00"' in xml and 'ytl="60.00"' in xml and ">undecided<" in xml
