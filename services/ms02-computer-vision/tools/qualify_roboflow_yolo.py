"""Audit a Roboflow YOLO export and create annotation review contact sheets."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import shutil
from collections import Counter, defaultdict
from pathlib import Path, PurePosixPath
from zipfile import ZipFile

import yaml
from PIL import Image, ImageDraw, ImageFont

SPLITS = ("train", "valid", "test")
IMAGE_SUFFIXES = {".bmp", ".jpeg", ".jpg", ".png", ".tif", ".tiff", ".webp"}
SHEET_SIZE = (1280, 1080)
CELL_SIZE = (320, 216)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def safe_extract(archive: Path, destination: Path) -> None:
    with ZipFile(archive) as zipped:
        for info in zipped.infolist():
            name = info.filename.replace("\\", "/")
            member = PurePosixPath(name)
            if member.is_absolute() or ".." in member.parts or re.match(r"^[A-Za-z]:", name):
                raise ValueError(f"unsafe archive path: {info.filename}")
            mode = info.external_attr >> 16
            if mode and (mode & 0o170000) == 0o120000:
                raise ValueError(f"symbolic link in archive: {info.filename}")
        if zipped.testzip() is not None:
            raise ValueError("ZIP CRC verification failed")
        destination.mkdir(parents=True, exist_ok=False)
        zipped.extractall(destination)


def load_names(dataset_root: Path) -> list[str]:
    config = yaml.safe_load((dataset_root / "data.yaml").read_text(encoding="utf-8"))
    names = config.get("names")
    if isinstance(names, dict):
        names = [names[key] for key in sorted(names, key=lambda value: int(value))]
    if config.get("nc") != len(names or []):
        raise ValueError("data.yaml nc does not match names")
    return names


def image_hash(path: Path) -> str:
    return sha256(path)


def dhash(path: Path) -> int:
    with Image.open(path) as image:
        pixels = list(image.convert("L").resize((9, 8)).getdata())
    value = 0
    for row in range(8):
        for column in range(8):
            value = (value << 1) | (pixels[row * 9 + column] > pixels[row * 9 + column + 1])
    return value


def parse_annotations(label_path: Path, class_count: int) -> tuple[list[dict], list[dict], Counter[str]]:
    boxes: list[dict] = []
    errors: list[dict] = []
    formats: Counter[str] = Counter()
    try:
        lines = label_path.read_text(encoding="utf-8").splitlines()
    except UnicodeDecodeError as exc:
        return boxes, [{"line": 0, "error": f"not UTF-8: {exc}"}], formats
    for line_number, line in enumerate(lines, start=1):
        fields = line.split()
        if len(fields) != 5 and (len(fields) < 7 or len(fields) % 2 == 0):
            errors.append(
                {
                    "line": line_number,
                    "error": f"expected 5 box fields or class plus polygon pairs, found {len(fields)}",
                }
            )
            continue
        try:
            class_id = int(fields[0])
            coordinates = list(map(float, fields[1:]))
        except ValueError:
            errors.append({"line": line_number, "error": "non-numeric class or coordinate"})
            continue
        if not 0 <= class_id < class_count:
            errors.append({"line": line_number, "error": f"class id {class_id} outside [0,{class_count - 1}]"})
            continue
        if not all(math.isfinite(value) for value in coordinates):
            errors.append({"line": line_number, "error": "non-finite coordinate"})
            continue
        if len(coordinates) == 4:
            x_center, y_center, width, height = coordinates
            if not (0 <= x_center <= 1 and 0 <= y_center <= 1 and 0 < width <= 1 and 0 < height <= 1):
                errors.append({"line": line_number, "error": "normalized coordinate/size outside valid range"})
                continue
            if (
                x_center - width / 2 < -1e-7
                or x_center + width / 2 > 1 + 1e-7
                or y_center - height / 2 < -1e-7
                or y_center + height / 2 > 1 + 1e-7
            ):
                errors.append({"line": line_number, "error": "box extends beyond image bounds"})
                continue
            formats["box"] += 1
        else:
            points = list(zip(coordinates[::2], coordinates[1::2], strict=True))
            if len(points) < 3 or any(not 0 <= value <= 1 for point in points for value in point):
                errors.append(
                    {"line": line_number, "error": "polygon requires at least 3 normalized points inside image bounds"}
                )
                continue
            left = min(point[0] for point in points)
            top = min(point[1] for point in points)
            right = max(point[0] for point in points)
            bottom = max(point[1] for point in points)
            if right <= left or bottom <= top:
                errors.append({"line": line_number, "error": "degenerate polygon"})
                continue
            x_center, y_center = (left + right) / 2, (top + bottom) / 2
            width, height = right - left, bottom - top
            formats["polygon_converted_to_bbox"] += 1
        boxes.append({"class_id": class_id, "xywh": [x_center, y_center, width, height]})
    return boxes, errors, formats


def draw_contact_sheets(dataset_root: Path, review_root: Path, names: list[str], records: list[dict]) -> int:
    visual_root = review_root / "visualizations"
    visual_root.mkdir(parents=True, exist_ok=True)
    font = ImageFont.load_default()
    sheets = 0
    colors = [(255, 74, 74), (66, 208, 104), (58, 154, 255), (255, 205, 58)]
    for split in SPLITS:
        split_rows = [record for record in records if record["split"] == split]
        for offset in range(0, len(split_rows), 16):
            page = Image.new("RGB", SHEET_SIZE, (245, 245, 245))
            canvas = ImageDraw.Draw(page)
            batch = split_rows[offset : offset + 16]
            for index, record in enumerate(batch):
                x0 = (index % 4) * CELL_SIZE[0]
                y0 = (index // 4) * CELL_SIZE[1]
                image_path = dataset_root / split / "images" / record["filename"]
                try:
                    with Image.open(image_path) as source:
                        image = source.convert("RGB")
                        image.thumbnail((CELL_SIZE[0] - 12, CELL_SIZE[1] - 42))
                        ox = x0 + (CELL_SIZE[0] - image.width) // 2
                        oy = y0 + 4
                        page.paste(image, (ox, oy))
                        draw = ImageDraw.Draw(page)
                        sx, sy = image.width / source.width, image.height / source.height
                        for box in record["boxes"]:
                            cx, cy, width, height = box["xywh"]
                            left = ox + (cx - width / 2) * source.width * sx
                            top = oy + (cy - height / 2) * source.height * sy
                            right = ox + (cx + width / 2) * source.width * sx
                            bottom = oy + (cy + height / 2) * source.height * sy
                            color = colors[box["class_id"] % len(colors)]
                            draw.rectangle((left, top, right, bottom), outline=color, width=2)
                            draw.text(
                                (left + 2, top + 2),
                                names[box["class_id"]],
                                fill=color,
                                font=font,
                                stroke_width=2,
                                stroke_fill=(0, 0, 0),
                            )
                except (OSError, IndexError, ZeroDivisionError):
                    canvas.text((x0 + 6, y0 + 8), f"UNREADABLE: {record['filename']}", fill=(190, 0, 0), font=font)
                canvas.rectangle((x0, y0, x0 + CELL_SIZE[0] - 1, y0 + CELL_SIZE[1] - 1), outline=(150, 150, 150))
                canvas.text((x0 + 5, y0 + CELL_SIZE[1] - 32), record["filename"][:46], fill=(20, 20, 20), font=font)
                canvas.text(
                    (x0 + 5, y0 + CELL_SIZE[1] - 17),
                    f"{split} | boxes={len(record['boxes'])} | file index={offset + index + 1}",
                    fill=(30, 30, 30),
                    font=font,
                )
            page.save(visual_root / f"{split}-{offset // 16 + 1:02d}.jpg", quality=88, optimize=True)
            sheets += 1
    return sheets


def build_detection_dataset(dataset_root: Path, output_root: Path, names: list[str]) -> dict:
    if output_root.exists():
        raise FileExistsError(f"refusing to overwrite {output_root}")
    output_root.mkdir(parents=True)
    converted = Counter[str]()
    for split, source_split in (("train", "train"), ("valid", "valid"), ("test", "test")):
        source_images = dataset_root / source_split / "images"
        source_labels = dataset_root / source_split / "labels"
        target_images = output_root / split / "images"
        target_labels = output_root / split / "labels"
        target_images.mkdir(parents=True)
        target_labels.mkdir(parents=True)
        for image_path in sorted(path for path in source_images.iterdir() if path.suffix.lower() in IMAGE_SUFFIXES):
            target_image = target_images / image_path.name
            shutil.copy2(image_path, target_image)
            label_path = source_labels / f"{image_path.stem}.txt"
            boxes, errors, formats = (
                parse_annotations(label_path, len(names)) if label_path.is_file() else ([], [], Counter())
            )
            if errors:
                raise ValueError(f"invalid source labels in {label_path}: {errors[:2]}")
            converted.update(formats)
            text = "".join(
                "{} {:.10f} {:.10f} {:.10f} {:.10f}\n".format(box["class_id"], *box["xywh"])
                for box in boxes
            )
            (target_labels / f"{image_path.stem}.txt").write_text(text, encoding="utf-8")
    config = {
        "path": ".",
        "train": "train/images",
        "val": "valid/images",
        "test": "test/images",
        "nc": len(names),
        "names": names,
    }
    (output_root / "data.yaml").write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    return {
        "root": str(output_root),
        "annotation_rows": dict(converted),
        "boxes_written": sum(converted.values()),
        "source_polygons_converted_to_axis_aligned_bbox": converted["polygon_converted_to_bbox"],
    }


def audit(archive: Path, dataset_root: Path, review_root: Path) -> dict:
    names = load_names(dataset_root)
    class_instances: Counter[str] = Counter()
    class_images: Counter[str] = Counter()
    split_summary: dict[str, dict] = {}
    records: list[dict] = []
    missing_labels: list[str] = []
    empty_labels: list[str] = []
    orphan_labels: list[str] = []
    invalid_images: list[str] = []
    invalid_boxes: list[dict] = []
    annotation_formats: Counter[str] = Counter()
    hashes: dict[str, list[str]] = defaultdict(list)
    perceptual: list[tuple[str, int, str]] = []
    all_images: set[Path] = set()

    for split in SPLITS:
        image_dir = dataset_root / split / "images"
        label_dir = dataset_root / split / "labels"
        images = sorted(path for path in image_dir.iterdir() if path.suffix.lower() in IMAGE_SUFFIXES)
        labels = {path.stem: path for path in label_dir.glob("*.txt")}
        image_stems = {path.stem for path in images}
        split_summary[split] = {
            "images": len(images),
            "label_files": len(labels),
            "instances_by_class": dict.fromkeys(names, 0),
            "images_by_class": dict.fromkeys(names, 0),
        }
        for label_stem in sorted(set(labels) - image_stems):
            orphan_labels.append(f"{split}/{label_stem}.txt")
        for image_path in images:
            all_images.add(image_path)
            relative = image_path.relative_to(dataset_root).as_posix()
            label_path = labels.get(image_path.stem)
            if label_path is None:
                missing_labels.append(relative)
                boxes = []
                errors = []
            else:
                boxes, errors, formats = parse_annotations(label_path, len(names))
                annotation_formats.update(formats)
                if not label_path.read_text(encoding="utf-8").strip():
                    empty_labels.append(relative)
            if errors:
                invalid_boxes.append(
                    {
                        "image": relative,
                        "label": label_path.relative_to(dataset_root).as_posix() if label_path else None,
                        "errors": errors,
                    }
                )
            try:
                with Image.open(image_path) as image:
                    image.verify()
                with Image.open(image_path) as image:
                    width, height = image.size
                    if width <= 0 or height <= 0:
                        raise ValueError("zero-sized image")
            except (OSError, ValueError) as exc:
                invalid_images.append(f"{relative}: {exc}")
                width, height = 0, 0
            digest = image_hash(image_path)
            hashes[digest].append(relative)
            try:
                perceptual.append((relative, dhash(image_path), split))
            except OSError:
                pass
            image_classes = set()
            for box in boxes:
                class_id = box["class_id"]
                if 0 <= class_id < len(names):
                    name = names[class_id]
                    class_instances[name] += 1
                    split_summary[split]["instances_by_class"][name] += 1
                    image_classes.add(name)
            for name in image_classes:
                class_images[name] += 1
                split_summary[split]["images_by_class"][name] += 1
            records.append(
                {"filename": image_path.name, "split": split, "boxes": boxes, "width": width, "height": height}
            )

    exact_duplicates = [locations for locations in hashes.values() if len(locations) > 1]
    cross_split_exact = [
        locations for locations in exact_duplicates if len({path.split("/", 1)[0] for path in locations}) > 1
    ]
    near_cross_split: list[dict] = []
    for left_index, (left_name, left_hash, left_split) in enumerate(perceptual):
        for right_name, right_hash, right_split in perceptual[left_index + 1 :]:
            if left_split != right_split:
                distance = (left_hash ^ right_hash).bit_count()
                if distance <= 4:
                    near_cross_split.append({"left": left_name, "right": right_name, "dhash_distance": distance})
    file_manifest = []
    for file_path in sorted(path for path in dataset_root.rglob("*") if path.is_file()):
        file_manifest.append(
            {
                "path": file_path.relative_to(dataset_root).as_posix(),
                "size": file_path.stat().st_size,
                "sha256": sha256(file_path),
            }
        )
    sheets = draw_contact_sheets(dataset_root, review_root, names, records)
    nonzero = [count for count in class_instances.values() if count]
    return {
        "archive": {"path": str(archive), "size": archive.stat().st_size, "sha256": sha256(archive)},
        "dataset": {
            "root": str(dataset_root),
            "names_order": names,
            "class_count": len(names),
            "files_hashed": len(file_manifest),
            "file_manifest": file_manifest,
        },
        "counts": {
            "images": len(all_images),
            "by_split": split_summary,
            "instances_by_class": dict(class_instances),
            "images_by_class": dict(class_images),
            "instance_max_min_ratio": round(max(nonzero) / min(nonzero), 3) if nonzero else None,
        },
        "integrity": {
            "missing_label_files": missing_labels,
            "empty_label_files": empty_labels,
            "label_files_without_image": orphan_labels,
            "invalid_images": invalid_images,
            "invalid_annotations": invalid_boxes,
            "annotation_source_formats": dict(annotation_formats),
        },
        "duplicates": {
            "exact_image_duplicate_groups": exact_duplicates,
            "exact_cross_split_groups": cross_split_exact,
            "near_cross_split_candidates_dhash_hamming_le_4": near_cross_split,
        },
        "split_leakage": {
            "physical_part_or_session_metadata_present": False,
            "group_split_independence_verified": False,
            "note": (
                "Roboflow-generated file names contain source-like stems, but no authoritative "
                "acquisition/part/session map is supplied; the original split cannot be certified "
                "group-independent."
            ),
        },
        "visual_review": {
            "contact_sheets": sheets,
            "directory": str(review_root / "visualizations"),
            "requires_human_confirmation_of_box_coverage": True,
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--dataset-root", type=Path, required=True)
    parser.add_argument("--review-root", type=Path, required=True)
    parser.add_argument(
        "--bbox-output", type=Path, help="Create an independent YOLO detection-format copy with polygon AABBs"
    )
    args = parser.parse_args()
    report = audit(args.archive.resolve(), args.dataset_root.resolve(), args.review_root.resolve())
    if args.bbox_output:
        report["bbox_detection_copy"] = build_detection_dataset(
            args.dataset_root.resolve(), args.bbox_output.resolve(), report["dataset"]["names_order"]
        )
    args.review_root.mkdir(parents=True, exist_ok=True)
    (args.review_root / "audit-report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    manifest = [f"{entry['sha256']}  {entry['path']}" for entry in report["dataset"]["file_manifest"]]
    (args.review_root / "dataset-files.sha256").write_text("\n".join(manifest) + "\n", encoding="utf-8")
    integrity = report["integrity"]
    compact = {
        "archive": report["archive"],
        "counts": report["counts"],
        "integrity_counts": {key: len(value) for key, value in integrity.items() if isinstance(value, list)},
        "annotation_source_formats": integrity["annotation_source_formats"],
        "duplicate_counts": {key: len(value) for key, value in report["duplicates"].items() if isinstance(value, list)},
        "split_leakage": report["split_leakage"],
        "visual_review": report["visual_review"],
        "bbox_detection_copy": report.get("bbox_detection_copy"),
    }
    print(json.dumps(compact, indent=2))


if __name__ == "__main__":
    main()
