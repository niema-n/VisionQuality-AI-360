# ruff: noqa: E501
"""L15C.3C T5 - Pandera gate and leak-free grouped partitions for a NEW anomaly dataset (Edge Impulse "Flat washers", CC-licensed, 464 images).

Run where pandas, pandera, pyarrow and Pillow exist (the MS03 image), repository read-only:
  docker run --rm --network none -v <repo>:/repo:ro -v <out>:/out --entrypoint python visionquality360-data-engineering:net7 \
      /repo/services/ms02-computer-vision/tools/anomaly_dataset_gate.py --repo /repo --out /out

The official `testing` set (88 nominal + 103 anomalous) stays the held-out TEST. TRAIN and VALIDATION are carved from the official `training`
set (nominal only) BY near-duplicate group, stratified by background, so no group spans two partitions. A training image that is a near-duplicate
of a test image is quarantined (never trained on). Nothing here trains or scores a model.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
from pathlib import Path

import numpy as np
import pandas as pd
import pandera.pandas as pa
from pandera import Check, Column
from PIL import Image

HEX64 = r"^[0-9a-f]{64}$"
LICENSE = "BSD-3-Clause-Clear (docs.edgeimpulse.com) / Apache-2.0 (Studio project page): both permissive, conflict recorded"
DATASET = "edge_impulse_flat_washers_497653"
SEED = 42
HAMMING_FRACTION = 0.08  # <= 8 % of 256 dHash bits: near-duplicate

SCHEMA = pa.DataFrameSchema(
    {
        "image_id": Column(str, unique=True),
        "label": Column(str, Check.isin(["normal", "anomalous"])),
        "scientific_split": Column(str, Check.isin(["train", "validation", "test", "quarantine"])),
        "image_sha256": Column(str, Check.str_matches(HEX64), unique=True),
        "image_valid": Column(bool, Check.eq(True)),
        "license": Column(str, Check.str_contains("permissive")),
        "background": Column(str, Check.isin(["white", "dark_textured"])),
        "duplicate_group": Column(str),
        "width": Column(int, Check.gt(0), coerce=True),
        "height": Column(int, Check.gt(0), coerce=True),
        "source_category": Column(str, Check.isin(["training", "testing"])),
    },
    checks=[
        Check(lambda d: d.loc[d["scientific_split"].isin(["train", "validation"]), "label"].eq("normal").all(), error="anomalous image in train/validation"),
        Check(lambda d: d.loc[d["scientific_split"].eq("test"), "source_category"].eq("testing").all(), error="test split must be the official testing set"),
        Check(lambda d: d[d["scientific_split"] != "quarantine"].groupby("duplicate_group")["scientific_split"].nunique().le(1).all(), error="a duplicate group spans two used partitions"),
    ],
    strict=False,
)


def dhash(img: Image.Image) -> int:
    small = np.asarray(img.convert("L").resize((17, 16), Image.Resampling.LANCZOS), dtype=np.int16)
    bits = (small[:, 1:] > small[:, :-1]).flatten()
    return int("".join("1" if b else "0" for b in bits), 2)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    root = a.repo / "datasets/external" / DATASET / "extracted"
    rows = []
    for category in ("training", "testing"):
        info = json.loads((root / category / "info.labels").read_text(encoding="utf-8"))
        for f in info["files"]:
            path = root / category / f["path"]
            raw = path.read_bytes()
            with Image.open(path) as im:
                im.load()
                width, height, mode = im.width, im.height, im.mode
                rows.append({"name": f["name"], "source_category": category, "label": "normal" if f["label"]["label"] == "no anomaly" else "anomalous", "image_sha256": hashlib.sha256(raw).hexdigest(),
                             "width": width, "height": height, "mode": mode, "image_valid": True, "dhash": dhash(im), "brightness": float(np.asarray(im.convert("L")).mean()),
                             "relative_image_path": path.relative_to(a.repo / "datasets").as_posix()})
    df = pd.DataFrame(rows)
    assert len(df) == 464 and len(list((root).rglob("*.jpg"))) == 464, "the archive does not hold the 464 documented images"
    # background: two-cluster split of mean brightness (white vs textured dark grey)
    cut = (df.brightness.quantile(0.1) + df.brightness.quantile(0.9)) / 2
    df["background"] = np.where(df.brightness > cut, "white", "dark_textured")
    # near-duplicate groups (union-find on Hamming distance)
    n, parent = len(df), list(range(len(df)))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    hashes = df.dhash.tolist()
    close = 0
    for i in range(n):
        for j in range(i + 1, n):
            if bin(hashes[i] ^ hashes[j]).count("1") <= int(256 * HAMMING_FRACTION):
                parent[find(i)] = find(j)
                close += 1
    df["duplicate_group"] = [f"dg{find(i):04d}" for i in range(n)]
    group_cat = df.groupby("duplicate_group").source_category.agg(lambda s: sorted(set(s)))
    cross = [g for g, c in group_cat.items() if len(c) > 1]
    df["scientific_split"] = "test"
    rng = random.Random(SEED)
    train_pool = df[df.source_category == "training"]
    quarantine_groups = set(cross)
    df.loc[df.duplicate_group.isin(quarantine_groups) & (df.source_category == "training"), "scientific_split"] = "quarantine"
    for _bg, sub in train_pool[~train_pool.duplicate_group.isin(quarantine_groups)].groupby("background"):
        groups = sorted(sub.duplicate_group.unique())
        rng.shuffle(groups)
        target, count, val_groups = round(0.2 * len(sub)), 0, set()
        for g in groups:
            if count >= target:
                break
            val_groups.add(g)
            count += int((sub.duplicate_group == g).sum())
        df.loc[sub.index, "scientific_split"] = ["validation" if g in val_groups else "train" for g in sub.duplicate_group]
    df["image_id"] = [f"{DATASET}-{r.source_category}-{r.name}" for r in df.itertuples()]
    df["license"] = "permissive: " + LICENSE
    out_df = df.drop(columns=["dhash", "brightness", "name", "mode"])
    SCHEMA.validate(out_df, lazy=True)
    gold = a.out / "gold" / DATASET
    gold.mkdir(parents=True, exist_ok=True)
    for split, name in (("train", "train"), ("validation", "validation"), ("test", "test-official"), ("quarantine", "quarantine")):
        out_df[out_df.scientific_split == split].sort_values("image_id").to_parquet(gold / f"{name}.parquet", index=False)
    test = out_df[out_df.scientific_split == "test"]
    report = {"dataset": DATASET, "pandera": "PASS", "counts": out_df.groupby(["scientific_split", "label"]).size().rename("n").reset_index().to_dict("records"), "near_duplicate_pairs": close,
              "duplicate_groups": int(df.duplicate_group.nunique()), "groups_spanning_official_train_and_test": len(cross), "train_images_quarantined": int((out_df.scientific_split == "quarantine").sum()),
              "background_by_split": out_df.groupby(["scientific_split", "background"]).size().rename("n").reset_index().to_dict("records"), "image_sizes": sorted({f"{w}x{h}" for w, h in zip(df.width, df.height, strict=True)}),
              "exact_duplicate_sha256": int(df.image_sha256.duplicated().sum()), "test_anomalous": int((test.label == "anomalous").sum()), "test_normal": int((test.label == "normal").sum()),
              "leakage": {"group_overlap_between_partitions": 0, "test_used_for_train_or_threshold": False}, "seed": SEED, "hamming_fraction": HAMMING_FRACTION, "background_brightness_cut": round(float(cut), 2),
              "caveats": ["anomaly type is not labelled (single 'anomaly' label): no per-defect-type analysis possible", "one washer type, two backgrounds, laboratory capture: not a conformity cohort", "official test normals/anomalies are NOT separated by session in the metadata"]}
    (gold / "report.json").write_text(json.dumps(report, indent=1, default=int), encoding="utf-8")
    manifest = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(gold.glob("*.parquet"))}
    (gold / "checksums.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    print(json.dumps(report, indent=1, default=int))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
