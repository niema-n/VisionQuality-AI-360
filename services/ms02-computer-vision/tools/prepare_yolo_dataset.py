"""Convert reviewed, grouped fastener boxes to a leakage-checked YOLO dataset."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import shutil
from collections import defaultdict
from pathlib import Path

from PIL import Image

CLASSES = ("screw", "nut", "bolt", "washer")
SPLIT_THRESHOLDS = (70, 85)  # train / validation / test percentages
REQUIRED_COLUMNS = {"image_path", "class", "xmin", "ymin", "xmax", "ymax", "group_id"}


def confined(root: Path, relative: str) -> Path:
    """Resolve an input path and reject absolute paths, traversal and symlink escapes."""
    candidate = Path(relative)
    if candidate.is_absolute() or candidate.drive or ".." in candidate.parts:
        raise ValueError(f"image_path must be a safe relative path: {relative!r}")
    resolved_root = root.resolve(strict=True)
    resolved = (resolved_root / candidate).resolve(strict=True)
    if resolved_root not in resolved.parents or not resolved.is_file():
        raise ValueError(f"image path escapes source root or is not a file: {relative!r}")
    return resolved


def group_split(group_id: str, seed: int) -> str:
    """Assign every group deterministically to train/validation/test."""
    digest = hashlib.sha256(f"{seed}:{group_id}".encode()).digest()
    bucket = int.from_bytes(digest[:8], "big") % 100
    if bucket < SPLIT_THRESHOLDS[0]:
        return "train"
    if bucket < SPLIT_THRESHOLDS[1]:
        return "val"
    return "test"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", type=Path, required=True)
    parser.add_argument("--annotations", type=Path, required=True, help="Reviewed CSV with the documented schema")
    parser.add_argument("--output", type=Path, required=True, help="New output directory; it must not exist")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--qualification-receipt", type=Path, required=True, help="Pinned dataset/licence GO receipt")
    args = parser.parse_args()

    source_root = args.source_root.resolve(strict=True)
    annotations = args.annotations.resolve(strict=True)
    output = args.output.resolve()
    if output.exists():
        raise ValueError(f"output directory already exists: {output}")
    receipt = json.loads(args.qualification_receipt.read_text(encoding="utf-8"))
    if receipt.get("dataset_qualified") is not True or not receipt.get("dataset_version"):
        raise ValueError("dataset qualification receipt must set dataset_qualified=true and pin dataset_version")

    rows: dict[str, dict] = {}
    group_by_image: dict[str, str] = {}
    class_counts = defaultdict(int)
    split_class_counts = defaultdict(int)
    with annotations.open(newline="", encoding="utf-8-sig") as stream:
        reader = csv.DictReader(stream)
        if not reader.fieldnames or not REQUIRED_COLUMNS.issubset(reader.fieldnames):
            raise ValueError(f"CSV requires columns: {', '.join(sorted(REQUIRED_COLUMNS))}")
        for line_number, row in enumerate(reader, start=2):
            image_path = confined(source_root, row["image_path"].strip())
            relative = image_path.relative_to(source_root).as_posix()
            class_name = row["class"].strip().lower()
            group_id = row["group_id"].strip()
            coordinates = tuple(row[key].strip() for key in ("xmin", "ymin", "xmax", "ymax"))
            is_negative = class_name in {"", "none", "background"} and not any(coordinates)
            if (class_name not in CLASSES and not is_negative) or not group_id:
                raise ValueError(f"line {line_number}: unknown class, incomplete background row, or empty group_id")
            prior_group = group_by_image.setdefault(relative, group_id)
            if prior_group != group_id:
                raise ValueError(f"line {line_number}: inconsistent group_id for {relative}")
            item = rows.setdefault(relative, {"path": image_path, "group": group_id, "boxes": [], "background": False})
            if is_negative:
                item["background"] = True
                if item["boxes"]:
                    raise ValueError(f"line {line_number}: background marker conflicts with boxes for {relative}")
                continue
            if item["background"]:
                raise ValueError(f"line {line_number}: background marker conflicts with boxes for {relative}")
            try:
                box = tuple(float(value) for value in coordinates)
            except ValueError as exc:
                raise ValueError(f"line {line_number}: box coordinates must be numeric") from exc
            if not all(value >= 0 for value in box) or box[2] <= box[0] or box[3] <= box[1]:
                raise ValueError(f"line {line_number}: invalid half-open box {box}")
            item["boxes"].append((class_name, box))
            class_counts[class_name] += 1

    if not rows:
        raise ValueError("annotation CSV contains no rows")
    splits = {relative: group_split(item["group"], args.seed) for relative, item in rows.items()}
    group_splits = {item["group"]: splits[relative] for relative, item in rows.items()}
    if len(set(group_splits.values())) < 3:
        raise ValueError("group hash allocation produced an empty partition; collect more independent groups")
    for relative, item in rows.items():
        for class_name in {name for name, _ in item["boxes"]}:
            split_class_counts[(splits[relative], class_name)] += 1
    missing = [f"{split}/{class_name}" for split in ("train", "val", "test") for class_name in CLASSES
               if split_class_counts[(split, class_name)] == 0]
    if missing:
        raise ValueError(f"class coverage missing from partitions: {', '.join(missing)}")

    # Verify that exact encoded duplicates cannot cross a split, even if source paths differ.
    digest_splits: dict[str, set[str]] = defaultdict(set)
    for relative, item in rows.items():
        digest = hashlib.sha256(item["path"].read_bytes()).hexdigest()
        digest_splits[digest].add(splits[relative])
    leaked = [digest for digest, assigned in digest_splits.items() if len(assigned) > 1]
    if leaked:
        raise ValueError(
            f"{len(leaked)} exact duplicate image hashes cross partitions; merge their group_ids and retry"
        )

    output.mkdir(parents=True)
    counts = defaultdict(int)
    manifest = []
    for relative, item in sorted(rows.items()):
        split = splits[relative]
        digest = hashlib.sha256(item["path"].read_bytes()).hexdigest()
        image_id = hashlib.sha256(relative.encode("utf-8")).hexdigest()[:16]
        image_name = f"{image_id}{item['path'].suffix.lower()}"
        image_dest = output / "images" / split / image_name
        label_dest = output / "labels" / split / f"{image_id}.txt"
        image_dest.parent.mkdir(parents=True, exist_ok=True)
        label_dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(item["path"], image_dest)
        with Image.open(image_dest) as image:
            width, height = image.size
        lines = []
        for class_name, (xmin, ymin, xmax, ymax) in item["boxes"]:
            if xmax > width or ymax > height:
                raise ValueError(f"box outside image {relative}: {width}x{height}, {(xmin, ymin, xmax, ymax)}")
            center_x, center_y = (xmin + xmax) / (2 * width), (ymin + ymax) / (2 * height)
            box_width, box_height = (xmax - xmin) / width, (ymax - ymin) / height
            lines.append(f"{CLASSES.index(class_name)} {center_x:.8f} {center_y:.8f} {box_width:.8f} {box_height:.8f}")
        label_dest.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
        counts[split] += 1
        manifest.append({"image_id": image_id, "source_path": relative, "sha256": digest,
                         "group_id": item["group"], "split": split, "boxes": len(lines)})

    (output / "data.yaml").write_text(
        "path: " + output.as_posix() + "\ntrain: images/train\nval: images/val\ntest: images/test\n"
        + "names:\n" + "".join(f"  {index}: {name}\n" for index, name in enumerate(CLASSES)),
        encoding="utf-8",
    )
    (output / "manifest.json").write_text(json.dumps({
        "dataset_version": receipt["dataset_version"], "seed": args.seed,
        "class_map": list(CLASSES), "image_counts": dict(counts),
        "box_counts": dict(class_counts),
        "split_box_counts": {
            f"{split}/{class_name}": count for (split, class_name), count in sorted(split_class_counts.items())
        },
        "rows": manifest,
    }, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
