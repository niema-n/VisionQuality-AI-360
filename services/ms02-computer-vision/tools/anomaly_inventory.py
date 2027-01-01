# ruff: noqa: E501
"""L15C.3 T1/T2 - inventory and data-quality gate of the anomaly datasets and frozen models (read-only).

Run it where pandas, pandera and pyarrow exist (the MS03 image), with the repository mounted read-only:

  docker run --rm -v <repo>:/repo:ro -v <out>:/out --entrypoint python visionquality360-data-engineering:net7 \
      /repo/services/ms02-computer-vision/tools/anomaly_inventory.py --repo /repo --out /out

It re-reads the MS03 Gold manifests (written by the Pandera/DVC pipeline of L04/L06), re-checks them with an
anomaly-specific Pandera schema, re-hashes every image on disk against them, and compares the recorded DVC pointers.
It never opens a test image for training or selection: test files are only hashed for integrity.
"""

import argparse
import hashlib
import json
from pathlib import Path

import pandas as pd
import pandera.pandas as pa
from pandera import Check, Column

PRODUCTS = {
    "bottle": ("evidence/ms03-l04/gold/mvtec_ad-bottle", "evidence/ms03-l04/registry"),
    "metal_nut": ("evidence/ms03-l06/gold/mvtec_ad-metal_nut", "evidence/ms03-l06/registry/mvtec_ad-metal_nut"),
    "screw": ("evidence/ms03-l06/gold/mvtec_ad-screw", "evidence/ms03-l06/registry/mvtec_ad-screw"),
}
SPLITS = ["train", "validation", "test-official", "test-primary"]
HEX64 = r"^[0-9a-f]{64}$"

SCHEMA = pa.DataFrameSchema(
    {
        "image_id": Column(str, unique=True),
        "label": Column(str, Check.isin(["normal", "anomalous"])),
        "defect_type": Column(str),
        "scientific_split": Column(str, Check.isin(["train", "validation", "test"])),
        "image_sha256": Column(str, Check.str_matches(HEX64)),
        "image_valid": Column(bool, Check.eq(True)),
        "license": Column(str, Check.eq("CC BY-NC-SA 4.0")),
        "duplicate_group": Column(str),
        "width": Column(int, Check.gt(0), coerce=True),
        "height": Column(int, Check.gt(0), coerce=True),
    },
    checks=[
        Check(lambda d: ((d["label"] == "normal") == (d["defect_type"] == "good")).all(), error="label/defect_type mismatch"),
        Check(lambda d: d.loc[d["scientific_split"].isin(["train", "validation"]), "label"].eq("normal").all(), error="anomalous image in train/validation"),
        Check(lambda d: d["width"].nunique() == 1 and d["height"].nunique() == 1, error="mixed image sizes"),
    ],
    strict=False,
)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def product_report(repo: Path, product: str) -> dict:
    gold_root, registry = PRODUCTS[product]
    gold_dir = next(p for p in (repo / gold_root).iterdir() if p.is_dir())
    frames = {s: pd.read_parquet(gold_dir / f"{s}.parquet") for s in SPLITS}
    all_rows = pd.concat([frames["train"], frames["validation"], frames["test-official"]], ignore_index=True)
    out = {"gold_version": gold_dir.name, "counts": {s: len(f) for s, f in frames.items()}}
    try:
        SCHEMA.validate(all_rows, lazy=True)
        out["pandera"] = "PASS"
    except pa.errors.SchemaErrors as error:
        out["pandera"] = f"FAIL: {error.failure_cases.head(5).to_dict('records')}"
    train_val = pd.concat([frames["train"], frames["validation"]])
    test = frames["test-official"]
    shared_hash = set(train_val["image_sha256"]) & set(test["image_sha256"])
    shared_pixels = set(train_val["pixel_sha256"]) & set(test["pixel_sha256"])
    shared_groups = set(train_val["duplicate_group"]) & set(test["duplicate_group"])
    out["leakage"] = {"shared_file_sha256": len(shared_hash), "shared_pixel_sha256": len(shared_pixels), "shared_duplicate_groups": len(shared_groups)}
    out["test_defects"] = test["defect_type"].value_counts().to_dict()
    out["historical_status_test"] = test["demo_training_status"].value_counts().to_dict()
    out["image_size"] = [int(all_rows["width"].iloc[0]), int(all_rows["height"].iloc[0]), int(all_rows["channels"].iloc[0])]
    root = repo / "datasets" / product
    missing, mismatched = 0, 0
    for row in all_rows.itertuples():
        path = root / row.relative_image_path
        if not path.is_file():
            missing += 1
        elif sha256(path) != row.image_sha256:
            mismatched += 1
    out["files_checked"] = len(all_rows)
    out["files_missing"] = missing
    out["files_sha256_mismatch"] = mismatched
    release = json.loads((repo / registry / "release.json").read_text(encoding="utf-8-sig")) if (repo / registry / "release.json").exists() else None
    if release:
        out["dvc"] = {"version": release["dvc"], "pointers": release["pointers"], "gold_version_matches": release["versions"]["gold"] == gold_dir.name}
        gold_dvc = (repo / registry / "gold.dvc").read_text(encoding="utf-8") if (repo / registry / "gold.dvc").exists() else ""
        out["dvc"]["gold_pointer_matches_file"] = release["pointers"]["gold"].removesuffix(".dir") in gold_dvc
    else:
        out["dvc"] = {"note": "Bottle uses the legacy L04 registry; see evidence/ms03-l04/registry/*.dvc", "pointer_files": sorted(p.name for p in (repo / registry).glob("*.dvc"))}
    lic = root / "license.txt"
    out["licence_file_sha256"] = sha256(lic) if lic.exists() else None
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    report = {"products": {p: product_report(a.repo, p) for p in PRODUCTS}}
    frozen = json.loads((a.repo / "evidence/ms02-l09/models/frozen-l08.json").read_text(encoding="utf-8-sig"))
    report["frozen_models"] = {"keys": list(frozen)[:8], "files": {f: {"bytes": (a.repo / "evidence/ms02-l09/models" / f).stat().st_size, "sha256": sha256(a.repo / "evidence/ms02-l09/models" / f)} for f in ("bottle.pt", "metal_nut.pt", "screw.pt")}}
    bundle = json.loads((a.repo / "datasets/external/_exploratory/bundle/dataset_manifest.json").read_text(encoding="utf-8"))
    report["detection_bundle"] = {"boxes_per_class": bundle["boxes_per_class"], "per_source": bundle["per_source"]}
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "anomaly_inventory.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(json.dumps({p: {k: v for k, v in r.items() if k in ("pandera", "counts", "leakage", "files_checked", "files_missing", "files_sha256_mismatch")} for p, r in report["products"].items()}, indent=1))
    ok = all(r["pandera"] == "PASS" and r["files_missing"] == 0 and r["files_sha256_mismatch"] == 0 and not any(r["leakage"].values()) for r in report["products"].values())
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
