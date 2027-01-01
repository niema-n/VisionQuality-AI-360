"""Prepare a read-only deployment directory using the pinned L07 freeze."""

import argparse
import json
import shutil
import sys
from pathlib import Path

FROZEN_SHA256 = "61544055326a6d967bd94a12826062593adfe68102566a4b49e8651acde9d619"
PRODUCTS = ("bottle", "metal_nut", "screw")


def main():
    sys.path.insert(0, str(Path(__file__).resolve().parent / "benchmark"))
    from common import sha256

    parser = argparse.ArgumentParser(description=__doc__)
    root = Path(__file__).resolve().parents[2]
    parser.add_argument("--l07", type=Path, default=root / "evidence/ms04-l07")
    parser.add_argument("--output", type=Path, default=root / "evidence/ms02-l09/models")
    args = parser.parse_args()
    freeze = args.l07 / "frozen-l08.json"
    if sha256(freeze) != FROZEN_SHA256:
        raise ValueError("Unexpected L07 freeze")
    manifest = json.loads(freeze.read_bytes())
    args.output.mkdir(parents=True, exist_ok=True)
    for product in PRODUCTS:
        entry, = (run for run in manifest["runs"] if run["request"]["product"] == product
                  and run["request"]["model"] == "patchcore")
        source, = (args.l07 / "runs" / product / "patchcore").glob(f"*/{entry['run_id']}/model.pt")
        expected = entry["artifact_sha256"]["model.pt"]["sha256"]
        if sha256(source) != expected:
            raise ValueError(f"Unverified model for {product}")
        target = args.output / f"{product}.pt"
        if target.exists():
            if sha256(target) != expected:
                raise ValueError(f"Existing deployment model differs for {product}")
        else:
            staging = target.with_suffix(".tmp")
            shutil.copyfile(source, staging)
            if sha256(staging) != expected:
                raise ValueError(f"Model copy failed integrity check for {product}")
            staging.replace(target)
    staging = args.output / "frozen-l08.tmp"
    shutil.copyfile(freeze, staging)
    if sha256(staging) != FROZEN_SHA256:
        raise ValueError("Freeze copy failed integrity check")
    staging.replace(args.output / "frozen-l08.json")


if __name__ == "__main__":
    main()
