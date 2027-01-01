"""Harmonise MVTec Screws v1.1 to the four project classes while keeping the original oriented annotations.

Reads the extracted v1.1 folder (read-only) and writes into a NEW folder:
  hbb/images, hbb/labels     axis-aligned YOLO boxes of the four classes (Bolt, Nut, Screw, Washer), derived
  obb/images, obb/labels     the original oriented boxes as YOLO-OBB (class x1 y1 x2 y2 x3 y3 x4 y4, normalised)
  obb_original.csv           every original annotation unchanged: image, type, row, col, width, height, phi
  ambiguous_boxes.csv        boxes of types the taxonomy has not settled (type_008 by default) and their images
  quarantine.csv             images that contain an unresolved box: kept out of every partition until decided
  harmonization_report.json  counts, the decision applied and the SHA-256 of the source annotation file
Images are hard-linked (no extra disk); use --copy where hard links are not possible.

--type-008 decides the contested type: quarantine (default: boxes and their 249 images stay isolated), screw (the
decision recorded in external_sources.json after the visual check), bolt, or ignore (boxes dropped, images kept; this
leaves unlabelled objects, so it is meant for analysis only).
Quarantined images are linked only under quarantine/images and are absent from hbb/ and obb/. No data.yaml is written:
a YAML that sends train and val to the same folder would validate on training images. Build training data with
assemble_yolo.py from an assignments file; it refuses quarantined images and verifies the result.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import shutil
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
CANON = ["Bolt", "Nut", "Screw", "Washer"]
CONTESTED = "type_008"
DECISIONS = ("quarantine", "screw", "bolt", "ignore")


def corners(row: float, col: float, w: float, h: float, phi: float) -> list[tuple[float, float]]:
    """Image-plane corners of a README box: width axis at phi radians counter-clockwise on screen (y down)."""
    ux, uy = math.cos(phi), -math.sin(phi)
    vx, vy = -uy, ux
    return [(col + sx * w / 2 * ux + sy * h / 2 * vx, row + sx * w / 2 * uy + sy * h / 2 * vy)
            for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))]  # fmt: skip


def enclosing(points: list[tuple[float, float]], width: int, height: int) -> tuple[float, float, float, float] | None:
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    x1, y1, x2, y2 = max(0.0, min(xs)), max(0.0, min(ys)), min(float(width), max(xs)), min(float(height), max(ys))
    if x2 - x1 < 1 or y2 - y1 < 1:
        return None
    return (x1 + x2) / 2 / width, (y1 + y2) / 2 / height, (x2 - x1) / width, (y2 - y1) / height


def link(source: Path, target: Path, copy: bool) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    if copy:
        shutil.copyfile(source, target)
        return
    try:
        os.link(source, target)
    except OSError:
        shutil.copyfile(source, target)


def harmonise(root: Path, out: Path, decision: str = "quarantine", copy: bool = False) -> dict:
    if decision not in DECISIONS:
        raise ValueError(f"decision must be one of {DECISIONS}")
    if out.exists() and any(out.iterdir()):
        raise FileExistsError(f"output folder is not empty: {out}")
    sources = json.loads((HERE / "external_sources.json").read_text(encoding="utf-8"))["sources"]["mvtec_screws"]
    mapping = dict(sources["class_mapping"])
    if decision in {"screw", "bolt"}:
        mapping[CONTESTED] = decision.capitalize()
    elif decision == "ignore":
        mapping[CONTESTED] = None
    data = json.loads((root / "mvtec_screws.json").read_text(encoding="utf-8"))
    names = {c["id"]: c["name"] for c in data["categories"]}
    by_image: dict[int, list] = {}
    for a in data["annotations"]:
        by_image.setdefault(a["image_id"], []).append(a)
    for sub in ("hbb/images", "hbb/labels", "obb/images", "obb/labels"):
        (out / sub).mkdir(parents=True, exist_ok=True)
    original, ambiguous, quarantine = [], [], []
    per_class: Counter = Counter()
    for image in sorted(data["images"], key=lambda i: i["file_name"]):
        width, height, stem = image["width"], image["height"], Path(image["file_name"]).stem
        hbb_lines, obb_lines, unresolved = [], [], 0
        for a in by_image.get(image["id"], []):
            row, col, w, h, phi = a["bbox"]
            kind = names[a["category_id"]]
            original.append([image["file_name"], kind, row, col, w, h, phi])
            if kind == CONTESTED and decision == "quarantine":
                unresolved += 1
                ambiguous.append([image["file_name"], kind, row, col, w, h, phi, "unresolved bolt/screw type"])
                continue
            target = mapping.get(kind)
            if target is None:
                continue
            box = enclosing(corners(row, col, w, h, phi), width, height)
            if box is None:
                continue
            index = CANON.index(target)
            per_class[target] += 1
            hbb_lines.append(f"{index} " + " ".join(f"{v:.6f}" for v in box))
            pts = corners(row, col, w, h, phi)
            obb_lines.append(f"{index} " + " ".join(f"{min(max(x / width, 0), 1):.6f} {min(max(y / height, 0), 1):.6f}"
                                                   for x, y in pts))  # fmt: skip
        source_image = root / "images" / image["file_name"]
        if unresolved:
            quarantine.append([image["file_name"], unresolved])
            link(source_image, out / "quarantine" / "images" / image["file_name"], copy)
            continue
        for kind_dir, lines in (("hbb", hbb_lines), ("obb", obb_lines)):
            link(source_image, out / kind_dir / "images" / image["file_name"], copy)
            (out / kind_dir / "labels" / f"{stem}.txt").write_text(
                "".join(line + "\n" for line in lines), encoding="utf-8"
            )
    (out / "README.txt").write_text(
        "No data.yaml on purpose: a provisional one would point train and val at the same images.\n"
        "Assign images to train / valid / test and build the bundle with assemble_yolo.py (--quarantine).\n"
        "Quarantined images exist only under quarantine/, never in hbb/ or obb/.\n",
        encoding="utf-8",
    )
    for name, header, rows in (
        ("obb_original.csv", ["image", "type", "row", "col", "width", "height", "phi_rad"], original),
        ("ambiguous_boxes.csv", ["image", "type", "row", "col", "width", "height", "phi_rad", "reason"], ambiguous),
        ("quarantine.csv", ["image", "unresolved_boxes"], quarantine),
    ):
        with (out / name).open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(header)
            writer.writerows(rows)
    report = {"source": "MVTec Screws v1.1 (CC BY-NC-SA 4.0, non-commercial)", "decision_type_008": decision,
              "annotation_sha256": hashlib.sha256((root / "mvtec_screws.json").read_bytes()).hexdigest(),
              "images": len(data["images"]), "original_boxes": len(original), "ambiguous_boxes": len(ambiguous),
              "quarantined_images": len(quarantine),
              "usable_images": len(data["images"]) - len(quarantine),
              "boxes_per_class": {c: per_class[c] for c in CANON},
              "note": "hbb boxes are derived and looser than the oriented originals, which are kept unchanged"}  # fmt: skip  # noqa: E501
    (out / "harmonization_report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    return report


def dominant_class(label: Path, fallback: str) -> str:
    """The most frequent project class of an image from its YOLO label (the file-name guess `screws` is not a class)."""
    if not label.is_file():
        return fallback
    counts = Counter(CANON[int(line.split()[0])].lower() for line in label.read_text(encoding="utf-8").splitlines()
                     if line.strip())  # fmt: skip
    return counts.most_common(1)[0][0] if counts else "empty"


def official_assignments(root: Path, harmonised: Path, groups_csv: Path | None = None) -> dict:
    """Assignments from MVTec's own train/val/test files for every image that is not in quarantine.

    Writes assignments_official.csv (image, split with valid for val). With a groups.csv from dedup_group_split
    analyze, also writes groups_usable.csv (the same rows without quarantined images) for the leakage check."""
    split_of = {}
    for name, split in (("train", "train"), ("val", "valid"), ("test", "test")):
        for image in json.loads((root / f"mvtec_screws_{name}.json").read_text(encoding="utf-8"))["images"]:
            split_of[image["file_name"]] = split
    with (harmonised / "quarantine.csv").open(encoding="utf-8", newline="") as handle:
        blocked = {r["image"] for r in csv.DictReader(handle)}
    rows = [{"image": k, "split": v} for k, v in sorted(split_of.items()) if k not in blocked]
    with (harmonised / "assignments_official.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["image", "split"])
        writer.writeheader()
        writer.writerows(rows)
    if groups_csv is not None:
        with groups_csv.open(encoding="utf-8-sig", newline="") as handle:
            source = list(csv.DictReader(handle))
        labels = harmonised / "hbb" / "labels"
        usable = [{**r, "class": dominant_class(labels / (Path(r["image"]).stem + ".txt"), r["class"])}
                  for r in source if r["image"] not in blocked]  # fmt: skip
        with (harmonised / "groups_usable.csv").open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(source[0]))
            writer.writeheader()
            writer.writerows(usable)
    counts = Counter(r["split"] for r in rows)
    return {"assigned": len(rows), "per_split": dict(counts), "quarantined": len(blocked)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--data", type=Path, required=True, help="extracted v1.1 folder")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--type-008", choices=DECISIONS, default="quarantine")
    parser.add_argument("--copy", action="store_true")
    parser.add_argument("--official-assignments", action="store_true", help="also write the official splits")
    parser.add_argument("--groups", type=Path, help="groups.csv of the images, for groups_usable.csv")
    args = parser.parse_args()
    try:
        print(json.dumps(harmonise(args.data, args.out, args.type_008, args.copy), indent=1))
        if args.official_assignments:
            print(json.dumps(official_assignments(args.data, args.out, args.groups)))
    except (OSError, ValueError, KeyError) as error:
        print(f"refused: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
