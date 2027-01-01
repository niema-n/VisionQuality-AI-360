"""Build the SIMULATION pack: authorised local images that stand in for a webcam feed while no physical part exists.

  simulation_pack.py --index relevance_index.csv --out DIR [--per-class 10] [--seed 42] [--max-side 960]
Picks per-class images (default 10 of each of Bolt, Nut, Screw, Washer = 40) from the usable rows of the relevance
index, never from a quarantined image or a NO_GO or HOLD source, one image per pixel group, pure scenes only (every box
of the image is of the class), spread round-robin over the sources that hold the class. The images are copied as
SIM-001.png... in a fixed pseudo-random order (so the stream mixes classes) with a manifest that says
`"simulation": true`, the expected class and the origin of each image, and the SHA-256 of every file. The portal's
Simulation button reads exactly this folder. The pack is NOT a capture: its names start with SIM-, which the webcam
tools treat like the pilot prefix (excluded from every training bundle, never valid for the webcam plan), and it
is never evidence for the independent webcam qualification. Pillow is needed only for an image above --max-side.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import random
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import build_exploratory as be  # noqa: E402
import merge_sources as ms  # noqa: E402

ADMISSIBLE = {"GO", "GO_CONDITIONAL", "GO_ACADEMIC"}
NOTICE = ("SIMULATION: images of local, authorised datasets played as a video feed. Not a physical capture, not the "
          "independent webcam set, never used for training, validation or test of the qualification.")
NOT_FOR = ["independent webcam set", "webcam validation", "webcam test", "training bundle", "qualification evidence"]


class PackError(ValueError):
    """The pack cannot be built from the index."""


def pure_class(classes: str) -> str | None:
    """The class of an image whose boxes are all of one class, else None."""
    found = {item.split(":")[0] for item in classes.split(";") if item}
    return found.pop() if len(found) == 1 else None


def select(rows: list[dict], per_class: int, seed: int) -> dict[str, list[dict]]:
    pool: dict[str, dict[str, list[dict]]] = {c: defaultdict(list) for c in ms.CANON}
    for row in rows:
        klass = pure_class(row["classes"])
        if row["status"] != "usable" or row["decision"] not in ADMISSIBLE or klass is None:
            continue
        pool[klass][row["source"]].append(row)
    chosen: dict[str, list[dict]] = {}
    for klass in ms.CANON:
        rng = random.Random(f"{seed}-{klass}")
        queues = {}
        for source in sorted(pool[klass]):
            members = sorted(pool[klass][source], key=lambda r: r["image"])
            rng.shuffle(members)
            queues[source] = members
        taken, groups, order = [], set(), list(queues)
        while len(taken) < per_class and any(queues.values()):
            for source in order:
                while queues[source]:
                    row = queues[source].pop(0)
                    group = row.get("group_id") or f"{source}/{row['image']}"
                    if f"{source}:{group}" not in groups:
                        groups.add(f"{source}:{group}")
                        taken.append(row)
                        break
                if len(taken) == per_class:
                    break
        if len(taken) < per_class:
            raise PackError(f"only {len(taken)} independent usable {klass} images, {per_class} needed")
        chosen[klass] = taken
    return chosen


def build(index_csv: Path, out: Path, per_class: int = 10, seed: int = 42, max_side: int = 960) -> dict:
    if out.exists() and any(out.iterdir()):
        raise FileExistsError(f"output folder is not empty: {out}")
    with index_csv.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    chosen = select(rows, per_class, seed)
    flat = [(klass, row) for klass, items in chosen.items() for row in items]
    random.Random(seed).shuffle(flat)
    out.mkdir(parents=True, exist_ok=True)
    images = []
    for number, (klass, row) in enumerate(flat, 1):
        source = Path(row["path"])
        target = be.shrink(source, out / f"SIM-{number:03d}{source.suffix.lower()}", max_side)
        width, height = ms.image_size(target)
        images.append({
            "file": target.name, "expected_class": klass, "source": row["source"], "decision": row["decision"],
            "original_image": row["image"], "original_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
            "sha256": hashlib.sha256(target.read_bytes()).hexdigest(), "group_id": row.get("group_id", ""),
            "width": width, "height": height,
        })  # fmt: skip
    manifest = {
        "simulation": True, "notice": NOTICE, "not_for": NOT_FOR, "seed": seed, "per_class": per_class,
        "per_class_sources": {k: sorted({r["source"] for r in v}) for k, v in chosen.items()},
        "images": images,
    }  # fmt: skip
    (out / "simulation_pack.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    (out / "README_SIMULATION.txt").write_text(NOTICE + "\n", encoding="utf-8")
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--index", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--per-class", type=int, default=10)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--max-side", type=int, default=960)
    args = parser.parse_args()
    try:
        manifest = build(args.index, args.out, args.per_class, args.seed, args.max_side)
    except (PackError, FileExistsError, OSError, KeyError, ValueError) as error:
        print(f"refused: {error}", file=sys.stderr)
        return 2
    summary = {k: [i["source"] for i in manifest["images"] if i["expected_class"] == k] for k in ms.CANON}
    print(json.dumps({"images": len(manifest["images"]), "sources_per_class": {
        k: {s: v.count(s) for s in sorted(set(v))} for k, v in summary.items()}}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
