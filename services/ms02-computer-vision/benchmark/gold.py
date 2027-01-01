"""Prepare a hash-verified train/validation allowlist from two Gold manifests."""

import argparse
import hashlib
import re
from pathlib import Path

import pandas as pd
from common import canonical_json, read_json, sha256, write_json

HASH = re.compile(r"[0-9a-f]{64}")
IMAGE = re.compile(r"train/good/[A-Za-z0-9_-]+\.png")
COLUMNS = [
    "dataset_id", "gold_version", "dataset_version", "scientific_split", "original_split", "label", "defect_type",
    "relative_mask_path", "image_id", "duplicate_group", "relative_image_path", "image_sha256", "pixel_sha256",
    "pixel_mode", "width", "height", "previously_seen_demo", "used_in_demo_training", "demo_training_status",
]
IDENTITIES = ("image_id", "relative_image_path", "duplicate_group", "image_sha256", "pixel_sha256")


def validate_rows(frame, split, release, count) -> list[dict]:
    if split not in {"train", "validation"}:
        raise ValueError("Benchmark accepts only train and validation")
    expected = {
        "dataset_id": release["dataset_id"], "gold_version": release["versions"]["gold"],
        "dataset_version": release["versions"]["silver"], "scientific_split": split,
        "original_split": "train", "label": "normal", "defect_type": "good",
    }
    if (len(frame) != count or any(not frame[field].eq(value).all() or frame[field].isna().any()
                                   for field, value in expected.items())):
        raise ValueError(f"Unexpected Gold identity or assignments in {split}")
    eligible = frame.drop(columns="relative_mask_path")
    if (frame.relative_mask_path.notna().any() or not frame.image_id.is_unique
            or not frame.relative_image_path.is_unique or frame[IDENTITIES[0]].eq("").any()
            or frame.duplicate_group.eq("").any() or eligible.isna().any().any()):
        raise ValueError("Gold normal cohort has invalid references or duplicate identifiers")
    if (not frame.relative_image_path.str.fullmatch(IMAGE).all()
            or not frame.image_sha256.str.fullmatch(HASH).all() or not frame.pixel_sha256.str.fullmatch(HASH).all()
            or not frame.pixel_mode.isin(("L", "RGB")).all() or (frame[["width", "height"]] <= 0).any().any()):
        raise ValueError("Gold image metadata is invalid or outside the official train tree")
    if (not frame.demo_training_status.isin(("confirmed_used", "confirmed_not_used", "unknown", "ambiguous")).all()
            or not pd.api.types.is_bool_dtype(frame.previously_seen_demo)
            or not pd.api.types.is_bool_dtype(frame.used_in_demo_training)
            or not frame.used_in_demo_training.eq(frame.demo_training_status.eq("confirmed_used")).all()):
        raise ValueError("Gold exposure fields are invalid")
    return eligible.sort_values("image_id").to_dict("records")


def verify_disjoint(train, validation) -> None:
    for field in IDENTITIES:
        if {row[field] for row in train} & {row[field] for row in validation}:
            raise ValueError(f"Gold train and validation overlap on {field}")


def prepare(source: Path, destination: Path, product: str, config) -> None:
    release = read_json(source / "release.json")
    if release["dataset_id"] != f"mvtec_ad-{product}":
        raise ValueError("Release does not match requested product")
    index = source / "checksums.json"
    if sha256(index) != release["sha256"]["gold_checksums"]:
        raise ValueError("Gold checksum index differs from DVC registry")
    checksums = read_json(index)
    used_files = ("provenance.json", "train.parquet", "validation.parquet")
    if any(sha256(source / name) != checksums[name] for name in used_files):
        raise ValueError("Gold manifest or provenance checksum differs")
    provenance = read_json(source / "provenance.json")
    identity = {key: value for key, value in provenance.items() if key not in {"gold_version", "silver"}}
    gold = hashlib.sha256(canonical_json(identity)).hexdigest()
    if (gold != provenance["gold_version"] or gold != release["versions"]["gold"]
            or identity["dataset_id"] != release["dataset_id"] or identity["gold_schema"] != "1.0"
            or identity["silver_version"] != release["versions"]["silver"]
            or identity["silver_checksums_sha256"] != release["sha256"]["bronze_silver_checksums"]
            or identity["split_config"] != {"seed": config["seed"], "validation_percent": 20}):
        raise ValueError("Gold provenance is inconsistent with the pinned release")
    rows = {}
    for split in ("train", "validation"):
        frame = pd.read_parquet(source / f"{split}.parquet", columns=COLUMNS)
        rows[split] = validate_rows(frame, split, release, config["products"][product][split])
    verify_disjoint(rows["train"], rows["validation"])
    write_json(destination, {
        "release": release, "manifest_sha256": {name: checksums[name] for name in used_files},
        "seed": config["seed"], "cohorts": rows,
    })


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("product")
    args = parser.parse_args()
    prepare(Path("/inputs"), Path("/output/cohort.json"), args.product, read_json(Path("/code/config.json")))
