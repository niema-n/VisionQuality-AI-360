"""Check custom intake and the future native MVTec layout without opening L08."""

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest
from pandera.errors import SchemaErrors
from PIL import Image

spec = importlib.util.spec_from_file_location("custom_release", Path(__file__).parents[1] / "tools/custom_release.py")
custom_release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(custom_release)


def image(root, relative, value):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (24, 24), (value, 40, 100)).save(path)
    return path


def run(source, output, origin="custom", blocked=None):
    return custom_release.stage(source, output, product="new_product", origin=origin,
                                license_id="synthetic-fixture", blocked=blocked or {"a" * 64})


def test_native_layout_keeps_official_test_and_is_deterministic(tmp_path):
    source, output = tmp_path / "input", tmp_path / "output"
    output.mkdir()
    for i in range(10):
        image(source, f"train/good/{i}.png", i)
    image(source, "test/good/000.png", 100)
    image(source, "test/crack/000.png", 101)
    release = run(source, output, "mvtec_ad")
    assert release == run(source, output, "mvtec_ad")
    data = json.loads((release / "manifest.json").read_text())
    assert [row["split"] for row in data["images"]].count("validation") == 2
    labels = {row["label"] for row in data["images"] if row["split"] == "evaluation"}
    assert labels == {"normal", "crack"}


def test_excluded_and_duplicate_pixels_never_publish(tmp_path):
    source, output = tmp_path / "input", tmp_path / "output"
    output.mkdir()
    path = image(source, "train/normal/one.png", 3)
    image(source, "validation/normal/two.png", 3)
    image(source, "evaluation/normal/three.png", 4)
    image(source, "evaluation/crack/four.png", 5)
    with pytest.raises(ValueError, match="held-out exclusion"):
        run(source, output, blocked={hashlib.sha256(path.read_bytes()).hexdigest()})
    with pytest.raises(SchemaErrors):
        run(source, output)
    assert list(output.iterdir()) == []
