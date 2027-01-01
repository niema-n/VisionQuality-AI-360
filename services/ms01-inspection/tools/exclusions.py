"""Prepare local encoded and pixel digests for the held-out L08 images."""

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath

from ms01_inspection.images import inspect_image

EXPECTED = {"bottle": 83, "metal_nut": 115, "screw": 160}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("l08", type=Path)
    parser.add_argument("datasets", type=Path)
    parser.add_argument("output", type=Path)
    options = parser.parse_args()
    receipts = json.loads((options.l08 / "persistence.json").read_bytes())
    blocked = set()
    for product, count in EXPECTED.items():
        receipt, = (item for item in receipts if item["product"] == product and item["model"] == "patchcore")
        raw = (options.l08 / "runs" / product / "patchcore" / "predictions.json").read_bytes()
        if hashlib.sha256(raw).hexdigest() != receipt["artifacts"]["predictions.json"]:
            raise ValueError("L08 predictions evidence differs")
        rows = json.loads(raw)
        if len(rows) != count or len({row["image_id"] for row in rows}) != count:
            raise ValueError("Unexpected held-out cohort")
        for row in rows:
            relative = PurePosixPath(row["relative_image_path"])
            if relative.parts[:1] != ("test",) or ".." in relative.parts or row["scientific_split"] != "test":
                raise ValueError("Expected a held-out image path")
            root = (options.datasets / product / "test").resolve(strict=True)
            file = options.datasets / product / relative
            if not file.resolve(strict=True).is_relative_to(root):
                raise ValueError("Image path outside held-out root")
            info = inspect_image(file.read_bytes())
            if info.sha256 != row["image_sha256"]:
                raise ValueError("Held-out image differs from L08 receipts")
            blocked.update((info.sha256, info.pixels_sha256))
    pending = options.output.with_suffix(".tmp")
    pending.write_text("\n".join(sorted(blocked)) + "\n", encoding="ascii")
    pending.replace(options.output)
    print(f"Verified {sum(EXPECTED.values())} held-out images and wrote {len(blocked)} exclusion digests")


if __name__ == "__main__":
    main()
