"""A mirrored or turned copy of a photo gets the same invariant hash; different photos do not."""

import importlib.util
import random
import sys
from pathlib import Path

import pytest

Image = pytest.importorskip("PIL.Image")
SPEC = importlib.util.spec_from_file_location(
    "dedup_group_split", Path(__file__).parents[1] / "tools" / "dedup_group_split.py"
)
dg = importlib.util.module_from_spec(SPEC)
sys.modules["dedup_group_split"] = dg
SPEC.loader.exec_module(dg)


def photo(seed):
    rng = random.Random(seed)
    image = Image.new("L", (96, 64))
    image.putdata([(rng.randrange(256) // 64) * 60 + (x // 12) * 8 for x in range(96) for _ in range(64)])
    return image.resize((96, 64))


def test_flips_and_quarter_turns_share_the_invariant_hash_but_not_the_plain_one(tmp_path):
    base = photo(1)
    variants = {
        "orig": base,
        "flip": base.transpose(Image.Transpose.FLIP_LEFT_RIGHT),
        "r90": base.transpose(Image.Transpose.ROTATE_90),
        "r180": base.transpose(Image.Transpose.ROTATE_180),
    }
    hashes, plain = {}, {}
    for name, image in variants.items():
        image.save(tmp_path / f"{name}.png")
        hashes[name] = dg.dhash_invariant(tmp_path / f"{name}.png")
        plain[name] = dg.dhash(tmp_path / f"{name}.png")
    assert len(set(hashes.values())) == 1
    assert len(set(plain.values())) > 1


def test_different_photos_stay_apart_and_analyze_groups_the_copies(tmp_path):
    mirrored = photo(1).transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    for name, image in {"a": photo(1), "a_flip": mirrored, "b": photo(2)}.items():
        image.save(tmp_path / f"{name}.png")
    rows = {r["image"]: r for r in dg.analyze(tmp_path, invariant=True)}
    assert rows["a.png"]["group_id"] == rows["a_flip.png"]["group_id"] != rows["b.png"]["group_id"]
    assert "dhash_inv" in rows["a.png"]
    plain = {r["image"]: r for r in dg.analyze(tmp_path)}
    assert "dhash_inv" not in plain["a.png"]
