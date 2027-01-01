"""Create a locally retained, explicitly gated Colab dataset bundle."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


def digest(path: Path) -> str:
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset-root", type=Path, required=True)
    parser.add_argument("--audit-report", type=Path, required=True)
    parser.add_argument("--source-archive", type=Path, required=True)
    parser.add_argument("--output-zip", type=Path, required=True)
    args = parser.parse_args()
    root = args.dataset_root.resolve(strict=True)
    output = args.output_zip.resolve()
    if output.exists() or output.with_suffix(output.suffix + ".sha256").exists():
        raise FileExistsError(f"refusing to overwrite package outputs for {output}")
    report = json.loads(args.audit_report.read_text(encoding="utf-8"))
    archive_hash = digest(args.source_archive.resolve(strict=True))
    dataset_files = sorted(path for path in root.rglob("*") if path.is_file())
    dataset_manifest = [
        {"path": path.relative_to(root).as_posix(), "size": path.stat().st_size, "sha256": digest(path)}
        for path in dataset_files
    ]
    class_map = report["dataset"]["names_order"]
    counts = report["counts"]
    empty = len(report["integrity"]["empty_label_files"])
    near_duplicates = report["duplicates"]["near_cross_split_candidates_dhash_hamming_le_4"]
    qualification = {
        "dataset_version": "ARG_FIXINGS_3 v4 (2023-07-21)",
        "source_url": "https://universe.roboflow.com/bolts/arg_fixings_3/dataset/4",
        "source_archive_sha256": archive_hash,
        "class_map": class_map,
        "dataset_qualified": False,
        "decision": "NO-GO",
        "license_review": "HOLD",
        "annotation_review": "NO-GO",
        "group_split_review": "NO-GO",
        "ultralytics_license_review": "HOLD",
        "findings": {
            "images": counts["images"],
            "split_counts": {split: values["images"] for split, values in counts["by_split"].items()},
            "empty_label_files": empty,
            "invalid_image_files": len(report["integrity"]["invalid_images"]),
            "invalid_annotation_files": len(report["integrity"]["invalid_annotations"]),
            "source_box_rows": report["integrity"]["annotation_source_formats"].get("box", 0),
            "source_polygon_rows_converted_to_axis_aligned_bbox": report["integrity"]["annotation_source_formats"].get(
                "polygon_converted_to_bbox", 0
            ),
            "near_duplicate_cross_split_candidates": len(near_duplicates),
            "group_independence_verified": False,
            "human_visual_annotation_review": "pending",
            "source_asset_provenance": (
                "Roboflow user; original image rights and acquisition/part/session metadata "
                "not independently evidenced"
            ),
        },
    }
    readme = f"""# Colab candidate bundle — NO-GO gate

This package is prepared for review only. The Colab notebook must stop while `qualification.json` says NO-GO.
No training or upload to a Colab runtime is authorized by this package.

## Source and attribution

ARG_FIXINGS_3 v4 by Roboflow Universe publisher `bolts`, generated 2023-07-21.
Source: https://universe.roboflow.com/bolts/arg_fixings_3/dataset/4 . The archive states CC BY 4.0.
Attribution: “ARG_FIXINGS_3 v4 by bolts (Roboflow Universe), CC BY 4.0; source images and labels
converted for YOLO object detection.” Changes: 2,070 polygon rows were converted to their
axis-aligned bounding rectangles; 3,487 existing box rows were retained. The archive README says
it was provided by a Roboflow user and does not identify original image sources or acquisition sessions.

## Current blockers

- {empty} label files are empty; visual review has already found visible fasteners among the blank-labelled examples.
- {len(near_duplicates)} cross-split near-duplicate candidates need manual pair review and group reassignment.
- The original Train/Valid/Test split has no physical-part or session grouping evidence.
- Source-image provenance/authority and the applicable license basis require confirmation.
- Ultralytics private/commercial use requires an approved license decision for this project.

SHA-256 of the manually downloaded source ZIP: `{archive_hash}`.
`dataset-files.sha256` covers every file under `fasteners-yolo/`; `bundle_manifest.json` records the
same file roster and sizes. The outer ZIP SHA-256 is in the adjacent `.sha256` file.
"""
    receipt_text = json.dumps(qualification, indent=2)
    package_files = [(path, f"fasteners-yolo/{path.relative_to(root).as_posix()}") for path in dataset_files]
    package_files.append((None, "README.md"))
    package_files.append((None, "qualification.json"))
    manifest = [
        {"path": f"fasteners-yolo/{item['path']}", "size": item["size"], "sha256": item["sha256"]}
        for item in dataset_manifest
    ]
    manifest.extend(
        [
            {
                "path": "README.md",
                "size": len(readme.encode("utf-8")),
                "sha256": hashlib.sha256(readme.encode("utf-8")).hexdigest(),
            },
            {
                "path": "qualification.json",
                "size": len(receipt_text.encode("utf-8")),
                "sha256": hashlib.sha256(receipt_text.encode("utf-8")).hexdigest(),
            },
        ]
    )
    manifest_text = json.dumps({"bundle_status": "NO-GO / review only", "files": manifest}, indent=2)
    output.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(output, "x", ZIP_DEFLATED, compresslevel=1) as zipped:
        for source, arcname in package_files:
            if source is not None:
                zipped.write(source, arcname)
            elif arcname == "README.md":
                zipped.writestr(arcname, readme)
            else:
                zipped.writestr(arcname, receipt_text)
        zipped.writestr("dataset-files.sha256", "".join(f"{item['sha256']}  {item['path']}\n" for item in manifest))
        zipped.writestr("bundle_manifest.json", manifest_text)
    with ZipFile(output) as zipped:
        if zipped.testzip() is not None:
            raise ValueError("created package failed ZIP CRC validation")
    zip_hash = digest(output)
    output.with_suffix(output.suffix + ".sha256").write_text(f"{zip_hash}  {output.name}\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "zip": str(output),
                "size": output.stat().st_size,
                "sha256": zip_hash,
                "dataset_files": len(dataset_files),
                "status": "NO-GO / review only",
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
