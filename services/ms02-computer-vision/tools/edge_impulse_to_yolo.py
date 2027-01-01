"""Convert an Edge Impulse object-detection export (`bounding_boxes.labels`) into a YOLO26 detection dataset.

Offline and standard library only. It reads an already exported and licence-cleared archive; it never downloads
anything and never touches the source files. Every image must be assigned to train/valid/test by an assignments
CSV (`image,split`), normally produced by dedup_group_split.py, so that no physical-part group crosses a split.

Edge Impulse format (docs.edgeimpulse.com, "Edge Impulse labels"): {"version": 1, "files": [{"path", "name",
"category", "boundingBoxes": [{"label", "x", "y", "width", "height"}]}]} with x, y the top-left corner in pixels.
Output: <out>/<split>/images, <out>/<split>/labels, data.yaml (names list, class order Bolt, Nut, Screw, Washer)
and conversion_manifest.json (SHA-256 of every source image and label written, counts, every dropped box).
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import shutil
import struct
import sys
from dataclasses import dataclass
from pathlib import Path

CLASSES = ["Bolt", "Nut", "Screw", "Washer"]
SPLITS = ("train", "valid", "test")
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg"}


class ConversionError(ValueError):
    """The export or its assignments cannot be converted without guessing."""


@dataclass(frozen=True)
class Record:
    path: Path
    boxes: tuple[dict, ...]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def image_size(path: Path) -> tuple[int, int]:
    """(width, height) from a PNG IHDR or the first JPEG start-of-frame marker."""
    data = path.read_bytes()
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return struct.unpack(">II", data[16:24])
    if data[:2] == b"\xff\xd8":
        position = 2
        while position + 9 < len(data):
            if data[position] != 0xFF:
                position += 1
                continue
            marker = data[position + 1]
            if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
                return int.from_bytes(data[position + 7 : position + 9], "big"), int.from_bytes(
                    data[position + 5 : position + 7], "big"
                )
            position += 2 + int.from_bytes(data[position + 2 : position + 4], "big")
    raise ConversionError(f"unsupported or truncated image: {path}")


def class_id(label: str) -> int:
    lowered = {name.lower(): index for index, name in enumerate(CLASSES)}
    try:
        return lowered[label.strip().lower()]
    except KeyError:
        raise ConversionError(f"unknown class label {label!r}; expected one of {CLASSES}") from None


def read_records(root: Path) -> list[Record]:
    """Load every `bounding_boxes.labels` below root (root and per-category folders)."""
    files = sorted(root.rglob("bounding_boxes.labels"))
    if not files:
        raise ConversionError(f"no bounding_boxes.labels under {root}")
    records, seen = [], set()
    for label_file in files:
        document = json.loads(label_file.read_text(encoding="utf-8"))
        if document.get("version") != 1 or not isinstance(document.get("files"), list):
            raise ConversionError(f"unsupported label file layout: {label_file}")
        for entry in document["files"]:
            image = (label_file.parent / entry["path"]).resolve()
            if root.resolve() not in image.parents and image.parent != root.resolve():
                image = (root / entry["path"]).resolve()
            if root.resolve() not in image.parents:
                raise ConversionError(f"image path escapes the export: {entry['path']}")
            if image.suffix.lower() not in IMAGE_SUFFIXES or not image.is_file():
                raise ConversionError(f"missing or unsupported image: {entry['path']}")
            if image in seen:
                raise ConversionError(f"image listed twice: {entry['path']}")
            seen.add(image)
            records.append(Record(image, tuple(entry.get("boundingBoxes", []))))
    return records


def to_yolo(box: dict, width: int, height: int) -> tuple[tuple[float, float, float, float] | None, str | None]:
    """Normalized (cx, cy, w, h) for a top-left pixel box, clamped to the image; (None, reason) if unusable."""
    x1, y1 = float(box["x"]), float(box["y"])
    x2, y2 = x1 + float(box["width"]), y1 + float(box["height"])
    clamped = x1 < 0 or y1 < 0 or x2 > width or y2 > height
    x1, y1, x2, y2 = max(0.0, x1), max(0.0, y1), min(float(width), x2), min(float(height), y2)
    if x2 - x1 < 1 or y2 - y1 < 1:
        return None, "degenerate_after_clamp"
    values = ((x1 + x2) / 2 / width, (y1 + y2) / 2 / height, (x2 - x1) / width, (y2 - y1) / height)
    return values, "clamped" if clamped else None


def read_assignments(path: Path) -> dict[str, str]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assignments = {}
    for row in rows:
        if row["split"] not in SPLITS:
            raise ConversionError(f"split must be one of {SPLITS}: {row}")
        if row["image"] in assignments:
            raise ConversionError(f"image assigned twice: {row['image']}")
        assignments[row["image"]] = row["split"]
    return assignments


def output_name(record: Record, boxes: list[tuple[int, tuple]]) -> str:
    """Unique, stable file name: Edge Impulse names repeat across classes (1..100 per label)."""
    label = CLASSES[boxes[0][0]].lower() if boxes else "empty"
    return f"{label}_{record.path.stem}_{sha256(record.path)[:8]}{record.path.suffix.lower()}"


def key(root: Path, record: Record) -> str:
    return record.path.relative_to(root.resolve()).as_posix()


def convert(root: Path, assignments: dict[str, str], out: Path, *, include_unassigned: bool = False) -> dict:
    root = root.resolve()
    records = read_records(root)
    keys = {key(root, record) for record in records}
    missing = sorted(keys - set(assignments))
    extra = sorted(set(assignments) - keys)
    if extra:
        raise ConversionError(f"assignments name images that are not in the export: {extra[:3]}")
    if missing and not include_unassigned:
        raise ConversionError(f"{len(missing)} images have no split assignment, for example {missing[:3]}")
    if out.exists() and any(out.iterdir()):
        raise ConversionError(f"output directory is not empty: {out}")
    manifest: dict = {"classes": CLASSES, "images": [], "dropped_boxes": [], "counts": {s: 0 for s in SPLITS}}
    per_class = {s: [0] * len(CLASSES) for s in SPLITS}
    for split in SPLITS:
        (out / split / "images").mkdir(parents=True, exist_ok=True)
        (out / split / "labels").mkdir(parents=True, exist_ok=True)
    for record in sorted(records, key=lambda r: r.path):
        name = key(root, record)
        if name not in assignments:
            continue
        width, height = image_size(record.path)
        rows, notes = [], []
        for box in record.boxes:
            values, note = to_yolo(box, width, height)
            if values is None:
                manifest["dropped_boxes"].append({"image": name, "box": box, "reason": note})
                continue
            if note:
                notes.append(note)
            rows.append((class_id(box["label"]), values))
        split, target = assignments[name], output_name(record, rows)
        shutil.copyfile(record.path, out / split / "images" / target)
        text = "".join(f"{c} {v[0]:.6f} {v[1]:.6f} {v[2]:.6f} {v[3]:.6f}\n" for c, v in rows)
        label_path = out / split / "labels" / (Path(target).stem + ".txt")
        label_path.write_text(text, encoding="utf-8")
        for c, _ in rows:
            per_class[split][c] += 1
        manifest["counts"][split] += 1
        manifest["images"].append(
            {
                "source": name,
                "source_sha256": sha256(record.path),
                "output": f"{split}/images/{target}",
                "split": split,
                "width": width,
                "height": height,
                "boxes": len(rows),
                "label_sha256": hashlib.sha256(text.encode()).hexdigest(),
                "notes": sorted(set(notes)),
            }
        )
    manifest["boxes_per_class"] = {s: dict(zip(CLASSES, counts, strict=True)) for s, counts in per_class.items()}
    (out / "data.yaml").write_text(
        f"train: train/images\nval: valid/images\ntest: test/images\n\nnc: {len(CLASSES)}\nnames: {CLASSES}\n",
        encoding="utf-8",
    )
    (out / "conversion_manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--export", type=Path, required=True, help="directory of the extracted Edge Impulse export")
    parser.add_argument("--assignments", type=Path, required=True, help="CSV image,split from dedup_group_split.py")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        manifest = convert(args.export, read_assignments(args.assignments), args.out)
    except (ConversionError, OSError, KeyError, ValueError) as error:
        print(f"conversion refused: {error}", file=sys.stderr)
        return 2
    print(
        json.dumps(
            {
                "counts": manifest["counts"],
                "boxes_per_class": manifest["boxes_per_class"],
                "dropped_boxes": len(manifest["dropped_boxes"]),
            }
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
