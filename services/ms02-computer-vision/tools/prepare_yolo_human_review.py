"""Prepare spreadsheet queues for human review of a Roboflow YOLO export."""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path


def rows_from_report(dataset_root: Path, report: dict) -> tuple[list[dict], list[dict], list[dict]]:
    empty_by_image = {entry: None for entry in report["integrity"]["empty_label_files"]}
    empty_rows: list[dict] = []
    polygon_rows: list[dict] = []
    names = report["dataset"]["names_order"]
    for relative in sorted(empty_by_image):
        empty_rows.append(
            {
                "image": relative,
                "split_source": Path(relative).parts[0],
                "width": "",
                "height": "",
                "current_verdict": "",
                "corrected_boxes_json": "[]",
                "physical_part_or_session_group": "",
                "reviewer": "",
                "notes": "",
            }
        )
    for split in ("train", "valid", "test"):
        label_dir = dataset_root / split / "labels"
        for label_path in sorted(label_dir.glob("*.txt")):
            relative = f"{split}/images/{label_path.stem}"
            image_matches = list((dataset_root / split / "images").glob(label_path.stem + ".*"))
            if not image_matches:
                continue
            relative = image_matches[0].relative_to(dataset_root).as_posix()
            for line_no, line in enumerate(label_path.read_text(encoding="utf-8").splitlines(), start=1):
                fields = line.split()
                if len(fields) == 5:
                    continue
                class_id = int(fields[0])
                points = list(zip(map(float, fields[1::2]), map(float, fields[2::2]), strict=True))
                left = min(point[0] for point in points)
                top = min(point[1] for point in points)
                right = max(point[0] for point in points)
                bottom = max(point[1] for point in points)
                polygon_rows.append(
                    {
                        "image": relative,
                        "line": line_no,
                        "class_id": class_id,
                        "class_name": names[class_id],
                        "polygon_points_normalized_json": json.dumps(points, separators=(",", ":")),
                        "derived_bbox_xyxy_normalized_json": json.dumps(
                            [left, top, right, bottom], separators=(",", ":")
                        ),
                        "bbox_tight_and_correct": "",
                        "reviewer": "",
                        "notes": "",
                    }
                )
    pair_rows = [
        {
            "left_image": pair["left"],
            "right_image": pair["right"],
            "dhash_distance": pair["dhash_distance"],
            "relationship": "",
            "shared_group_id": "",
            "reviewer": "",
            "notes": "",
        }
        for pair in report["duplicates"]["near_cross_split_candidates_dhash_hamming_le_4"]
    ]
    return empty_rows, polygon_rows, pair_rows


def write_csv(path: Path, rows: list[dict]) -> None:
    if not rows:
        raise ValueError(f"refusing to write an empty review queue: {path.name}")
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset-root", type=Path, required=True)
    parser.add_argument("--audit-report", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    root = args.dataset_root.resolve(strict=True)
    output = args.output_dir.resolve()
    if output.exists():
        raise FileExistsError(f"refusing to overwrite {output}")
    report = json.loads(args.audit_report.read_text(encoding="utf-8"))
    empty_rows, polygon_rows, pair_rows = rows_from_report(root, report)
    output.mkdir(parents=True)
    write_csv(output / "empty-label-review.csv", empty_rows)
    write_csv(output / "polygon-bbox-review.csv", polygon_rows)
    write_csv(output / "near-duplicate-review.csv", pair_rows)
    instructions = {
        "dataset_source_sha256": report["archive"]["sha256"],
        "image_count": report["counts"]["images"],
        "empty_label_images": len(empty_rows),
        "polygon_rows_requiring_bbox_review": len(polygon_rows),
        "near_duplicate_pairs_requiring_group_review": len(pair_rows),
        "allowed_empty_verdicts": ["true_negative", "unannotated_object", "uncertain"],
        "allowed_pair_relationships": [
            "same_image_or_same_object",
            "same_capture_group",
            "similar_but_independent",
            "not_duplicate",
            "uncertain",
        ],
        "coordinate_convention": "normalized [0,1] original-image coordinates; bbox review rows use xyxy",
        "instruction": (
            "Use only direct visual evidence. Do not convert a background-like image into a negative "
            "without confirming every visible target object. Join a shared physical-part/capture group "
            "only when evidence supports it. Any uncertain item blocks training qualification."
        ),
    }
    (output / "review-instructions.json").write_text(json.dumps(instructions, indent=2), encoding="utf-8")
    print(json.dumps(instructions, indent=2))


if __name__ == "__main__":
    main()
