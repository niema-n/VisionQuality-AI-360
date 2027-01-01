"""Protect the import limits and the JPEG normalization of the Studio workbench."""

import importlib
import io
import sys
import zipfile
from pathlib import Path

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "workbench"))
workbench = importlib.import_module("api")


def image(kind, size=(32, 32), color=(120, 130, 140)):
    data = io.BytesIO()
    Image.new("RGB", size, color).save(data, kind)
    return data.getvalue()


def archive(members):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as bundle:
        for name, content in members.items():
            bundle.writestr(name, content)
    return data.getvalue()


def members(kind="JPEG", suffix="jpg"):
    names = ("train/normal", "validation/normal", "evaluation/normal", "evaluation/crack")
    return {f"{name}/s{index}.{suffix}": image(kind) for index, name in enumerate(names)}


def test_jpeg_members_become_lossless_pngs_and_png_members_are_kept(tmp_path):
    mixed = members() | {"train/normal/kept.png": image("PNG")}
    workbench.extract(archive(mixed), tmp_path)
    produced = sorted(path.relative_to(tmp_path).as_posix() for path in tmp_path.rglob("*") if path.is_file())
    assert produced == ["evaluation/crack/s3.png", "evaluation/normal/s2.png", "train/normal/kept.png",
                        "train/normal/s0.png", "validation/normal/s1.png"]
    for path in tmp_path.rglob("*.png"):
        with Image.open(path) as converted:
            assert converted.format == "PNG" and converted.mode in {"RGB", "L"}
    assert (tmp_path / "train/normal/kept.png").read_bytes() == mixed["train/normal/kept.png"]


def test_upper_case_extensions_are_accepted_but_a_collision_after_conversion_is_not(tmp_path):
    workbench.extract(archive(members(suffix="JPEG")), tmp_path / "a")
    clash = members() | {"train/normal/s0.png": image("PNG")}
    with pytest.raises(workbench.Rejected) as refusal:
        workbench.extract(archive(clash), tmp_path / "b")
    assert refusal.value.code == "duplicate_member"


@pytest.mark.parametrize(("content", "code"), [
    ({"train/normal/a.gif": b"GIF89a", "x/normal/b.png": b"", "c.png": b"", "d.png": b""}, "unexpected_member"),
    ({"train/normal/a.jpg": b"not an image", "validation/normal/b.jpg": b"x", "evaluation/normal/c.jpg": b"x",
      "evaluation/crack/d.jpg": b"x"}, "image_decode"),
    ({"train/normal/a.png": image("PNG")}, "archive_limits"),
])
def test_refusals_carry_an_actionable_code(tmp_path, content, code):
    with pytest.raises(workbench.Rejected) as refusal:
        workbench.extract(archive(content), tmp_path)
    assert refusal.value.code == code


def test_jpeg_larger_than_the_pixel_budget_is_refused_before_decoding():
    with pytest.raises(workbench.Rejected) as refusal:
        workbench.jpeg_to_png(image("JPEG", (2100, 2100)))
    assert refusal.value.code == "image_dimensions"


def test_operator_limits_are_bounded(monkeypatch):
    monkeypatch.setenv("STUDIO_MAX_ZIP_MIB", "16")
    assert workbench.configured("STUDIO_MAX_ZIP_MIB", 7, 1, 64) == 16 * 1
    monkeypatch.setenv("STUDIO_MAX_ZIP_MIB", "65")
    with pytest.raises(RuntimeError, match="between 1 and 64"):
        workbench.configured("STUDIO_MAX_ZIP_MIB", 7, 1, 64)
    monkeypatch.setenv("STUDIO_MAX_ZIP_MIB", "many")
    with pytest.raises(ValueError, match="invalid literal"):
        workbench.configured("STUDIO_MAX_ZIP_MIB", 7, 1, 64)
