"""Harmonise a downloaded detection source (YOLO or Roboflow COCO export) to Bolt, Nut, Screw, Washer.

  harmonize_source.py SOURCE_ID --data <dataset root> --out <NEW folder> [--groups]
Reads the dataset read-only through merge_sources (the mapping lives in external_sources.json) and writes
  images/, labels/        the usable images (hard links) and their YOLO boxes of the four classes
  quarantine/images/      images that must not be used as they are, with quarantine.csv (image, reason):
                          an excluded class (bearing, gear), an AMBIGUOUS class, conflicting overlapping classes, or no
                          usable box (it may hold unlabelled objects)
  ambiguous_boxes.csv     every box of an AMBIGUOUS class
  annotation_issues.csv   missing label file, non-positive box, box outside the image (clipped), tiny box (< 4 px),
                          duplicate box (same class, IoU > 0.9), conflicting classes (IoU > 0.7), unreadable image
  provenance.csv          image, source_group, original_split; the group is the photo a Roboflow export augmented
                          (file name before `.rf.`), so copies of one photo stay together
  harmonization_report.json
With --groups it also writes groups.csv (exact, flip/rotation-invariant pixel-confirmed near-duplicate and
provenance groups, class = the image's dominant class) with dedup_group_split; that step needs Pillow.
Nothing is deleted or modified.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import merge_sources as ms  # noqa: E402

CANON = ["Bolt", "Nut", "Screw", "Washer"]
MIN_SIDE_PX = 4
DUPLICATE_IOU = 0.9
CONFLICT_IOU = 0.7
CONFIRM_NCC = 0.99  # a near pair joins a group only when the pixels agree: plain backgrounds fool the hash
TOLERANCE = 0.01


def iou(a: tuple, b: tuple) -> float:
    ax1, ay1, ax2, ay2 = a[0] - a[2] / 2, a[1] - a[3] / 2, a[0] + a[2] / 2, a[1] + a[3] / 2
    bx1, by1, bx2, by2 = b[0] - b[2] / 2, b[1] - b[3] / 2, b[0] + b[2] / 2, b[1] + b[3] / 2
    inter = max(0.0, min(ax2, bx2) - max(ax1, bx1)) * max(0.0, min(ay2, by2) - max(ay1, by1))
    union = a[2] * a[3] + b[2] * b[3] - inter
    return inter / union if union > 0 else 0.0


def source_group(name: str) -> str:
    """The photo behind a Roboflow export file name: `<photo>_jpg.rf.<hash>.jpg` -> `<photo>`."""
    return name.split(".rf.")[0] if ".rf." in name else Path(name).stem


def link(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.link(source, target)
    except OSError:
        shutil.copyfile(source, target)


def clean_boxes(boxes: list, width: int | None, height: int | None) -> tuple[list, list[tuple[str, str]]]:
    """Valid mapped boxes [(class, cx, cy, w, h)] and the issues found, without changing the intent of a box."""
    issues, kept = [], []
    for name, cx, cy, w, h in boxes:
        if w <= 0 or h <= 0:
            issues.append(("non-positive box", f"{name} {w:.4f}x{h:.4f}"))
            continue
        x1, y1, x2, y2 = cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2
        if x1 < -TOLERANCE or y1 < -TOLERANCE or x2 > 1 + TOLERANCE or y2 > 1 + TOLERANCE:
            issues.append(("box outside the image, clipped", f"{name} {x1:.3f},{y1:.3f},{x2:.3f},{y2:.3f}"))
        x1, y1, x2, y2 = max(0.0, x1), max(0.0, y1), min(1.0, x2), min(1.0, y2)
        if x2 <= x1 or y2 <= y1:
            issues.append(("non-positive box", f"{name} outside the image entirely"))
            continue
        cx, cy, w, h = (x1 + x2) / 2, (y1 + y2) / 2, x2 - x1, y2 - y1
        if width and height and (w * width < MIN_SIDE_PX or h * height < MIN_SIDE_PX):
            issues.append(("tiny box (< 4 px)", f"{name} {w * width:.1f}x{h * height:.1f} px"))
        kept.append((name, cx, cy, w, h))
    return kept, issues


def harmonise(source: dict, root: Path, out: Path, with_groups: bool = False) -> dict:
    if out.exists() and any(out.iterdir()):
        raise FileExistsError(f"output folder is not empty: {out}")
    excluded = {c.lower() for c in source.get("exclude_images_with_classes", [])}
    for sub in ("images", "labels", "quarantine/images"):
        (out / sub).mkdir(parents=True, exist_ok=True)
    quarantine, ambiguous, issues, provenance = [], [], [], []
    per_class: Counter = Counter()
    reasons: Counter = Counter()
    originals: Counter = Counter()
    seen: set[str] = set()
    for image, split, boxes, _polygons in ms.items_for(source, root):
        name = image.name
        if name in seen:
            issues.append([name, "duplicate file name in the source", split])
            continue
        seen.add(name)
        originals[split] += 1
        if not image.is_file():
            issues.append([name, "label without image file", split])
            continue
        try:
            width, height = ms.image_size(image)
        except (ms.MergeError, OSError, ValueError) as error:
            issues.append([name, "unreadable image", str(error)[:80]])
            continue
        label_file = image.parent.parent / "labels" / (image.stem + ".txt")
        if source["format"] == "yolo" and not label_file.is_file():
            issues.append([name, "missing label file", split])
        provenance.append([name, source_group(name), split])
        mapped, reason = [], None
        for box in boxes:
            target = ms.map_class(source, box[0])
            if box[0].lower() in excluded:
                reason = reason or f"excluded class {box[0]}"
            elif target == "AMBIGUOUS":
                ambiguous.append([name, box[0], *(f"{v:.6f}" for v in box[1:]), "no single project class"])
                reason = reason or f"ambiguous class {box[0]}"
            elif target:
                mapped.append((target, *box[1:]))
        usable, found = clean_boxes(mapped, width, height)
        issues += [[name, kind, detail] for kind, detail in found]
        deduped: list = []
        for box in usable:
            twin = next((o for o in deduped if iou(o[1:], box[1:]) > DUPLICATE_IOU and o[0] == box[0]), None)
            if twin:
                issues.append([name, "duplicate box (same class, IoU > 0.9)", box[0]])
                continue
            clash = next((o for o in deduped if iou(o[1:], box[1:]) > CONFLICT_IOU and o[0] != box[0]), None)
            if clash:
                issues.append([name, "conflicting classes (IoU > 0.7)", f"{clash[0]} / {box[0]}"])
                reason = reason or f"conflicting classes {clash[0]} / {box[0]}"
            deduped.append(box)
        if not reason and not deduped:
            reason = "no usable box (the image may hold unlabelled objects)"
        if reason:
            quarantine.append([name, reason])
            reasons[" ".join(reason.split()[:2])] += 1
            link(image, out / "quarantine" / "images" / name)
            continue
        link(image, out / "images" / name)
        lines = [f"{CANON.index(c)} {cx:.6f} {cy:.6f} {w:.6f} {h:.6f}" for c, cx, cy, w, h in deduped]
        (out / "labels" / f"{Path(name).stem}.txt").write_text("".join(line + "\n" for line in lines), encoding="utf-8")
        per_class.update(c for c, *_ in deduped)
    tables = (
        ("quarantine.csv", ["image", "reason"], quarantine),
        ("ambiguous_boxes.csv", ["image", "class", "cx", "cy", "w", "h", "reason"], ambiguous),
        ("annotation_issues.csv", ["image", "issue", "detail"], issues),
        ("provenance.csv", ["image", "source_group", "original_split"], provenance),
    )
    for file, header, rows in tables:
        with (out / file).open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(header)
            writer.writerows(rows)
    used = len(provenance) - len(quarantine)
    report = {
        "source": source["name"], "license": source["license"], "decision": source.get("decision"),
        "images_read": sum(originals.values()), "original_splits": dict(originals), "usable_images": used,
        "quarantined_images": len(quarantine), "quarantine_reasons": dict(reasons),
        "ambiguous_boxes": len(ambiguous), "boxes_per_class": {c: per_class[c] for c in CANON},
        "annotation_issues": dict(Counter(i[1] for i in issues)),
        "photo_groups": len({p[1] for p in provenance}),
    }  # fmt: skip
    if with_groups and used:
        report["groups"] = write_groups(out)
    (out / "harmonization_report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    return report


def write_groups(out: Path) -> dict:
    """groups.csv for the usable images: exact, flip/rotation-invariant near and provenance groups."""
    import dedup_group_split as dg  # noqa: PLC0415

    with (out / "provenance.csv").open(encoding="utf-8", newline="") as handle:
        provenance = {r["image"]: r["source_group"] for r in csv.DictReader(handle)
                      if (out / "images" / r["image"]).is_file()}  # fmt: skip
    classes = {}
    for image in provenance:
        text = (out / "labels" / (Path(image).stem + ".txt")).read_text(encoding="utf-8")
        counts = Counter(CANON[int(line.split()[0])] for line in text.splitlines() if line.strip())
        classes[image] = counts.most_common(1)[0][0].lower() if counts else "empty"
    rows = dg.analyze(out / "images", provenance=provenance, classes=classes, invariant=True, confirm=CONFIRM_NCC)
    dg.write_csv(out / "groups.csv", rows)
    sizes = Counter(r["group_id"] for r in rows)
    return {"images": len(rows), "groups": len(sizes),
            "images_in_multi_image_groups": sum(n for n in sizes.values() if n > 1)}  # fmt: skip


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("source")
    parser.add_argument("--data", type=Path, required=True, help="dataset root (the folder with data.yaml or train/)")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--groups", action="store_true")
    args = parser.parse_args()
    try:
        source = ms.load_sources()[args.source]
        print(json.dumps(harmonise(source, args.data, args.out, args.groups), indent=1))
    except (OSError, ValueError, KeyError, ms.MergeError) as error:
        print(f"refused: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
