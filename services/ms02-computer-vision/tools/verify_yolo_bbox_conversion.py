"""Compare each derived YOLO box with its source box or polygon bounding rectangle."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

SPLITS = ("train", "valid", "test")


def parse_line(line: str, source: str, line_number: int) -> tuple[int, tuple[float, float, float, float]]:
    fields = line.split()
    if len(fields) < 5 or (len(fields) != 5 and (len(fields) < 7 or len(fields) % 2 == 0)):
        raise ValueError(f"{source}:{line_number}: unsupported annotation field count {len(fields)}")
    class_id = int(fields[0])
    values = tuple(map(float, fields[1:]))
    if len(values) == 4:
        x, y, width, height = values
        expected = (x - width / 2, y - height / 2, x + width / 2, y + height / 2)
        return class_id, expected
    xs, ys = values[::2], values[1::2]
    left, top, right, bottom = min(xs), min(ys), max(xs), max(ys)
    return class_id, (left, top, right, bottom)


def to_xyxy(line: str, source: str, line_number: int) -> tuple[int, tuple[float, float, float, float]]:
    fields = line.split()
    if len(fields) != 5:
        raise ValueError(f"{source}:{line_number}: derived label must contain 5 YOLO bbox fields")
    class_id = int(fields[0])
    x, y, width, height = map(float, fields[1:])
    return class_id, (x - width / 2, y - height / 2, x + width / 2, y + height / 2)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", type=Path, required=True)
    parser.add_argument("--bbox-root", type=Path, required=True)
    args = parser.parse_args()
    source_root = args.source_root.resolve(strict=True)
    bbox_root = args.bbox_root.resolve(strict=True)
    counts = {"source_boxes": 0, "source_polygons": 0, "verified_boxes": 0}
    mismatches: list[str] = []
    for split in SPLITS:
        source_dir = source_root / split / "labels"
        target_dir = bbox_root / split / "labels"
        for source_path in sorted(source_dir.glob("*.txt")):
            target_path = target_dir / source_path.name
            if not target_path.is_file():
                mismatches.append(f"missing derived label {split}/{source_path.name}")
                continue
            source_lines = source_path.read_text(encoding="utf-8").splitlines()
            target_lines = target_path.read_text(encoding="utf-8").splitlines()
            if len(source_lines) != len(target_lines):
                mismatches.append(f"row count differs for {split}/{source_path.name}")
                continue
            for line_number, (source_line, target_line) in enumerate(zip(source_lines, target_lines, strict=True), 1):
                fields = source_line.split()
                source_key = "source_boxes" if len(fields) == 5 else "source_polygons"
                counts[source_key] += 1
                source_class, source_xyxy = parse_line(source_line, str(source_path), line_number)
                target_class, target_xyxy = to_xyxy(target_line, str(target_path), line_number)
                coordinates_differ = any(
                    abs(a - b) > 1e-8
                    for a, b in zip(source_xyxy, target_xyxy, strict=True)
                )
                if source_class != target_class or coordinates_differ:
                    mismatches.append(f"bbox mismatch at {split}/{source_path.name}:{line_number}")
                else:
                    counts["verified_boxes"] += 1
    result = {"source_root": str(source_root), "bbox_root": str(bbox_root), "counts": counts, "mismatches": mismatches}
    print(json.dumps(result, indent=2))
    if mismatches:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
