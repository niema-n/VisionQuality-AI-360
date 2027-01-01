"""Create a review-only split manifest that keeps every dHash candidate component together."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

SPLITS = ("train", "valid", "test")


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
    image_hashes = {
        item["path"]: item["sha256"]
        for item in report["dataset"]["file_manifest"]
        if "/images/" in item["path"]
    }
    parent = {path: path for path in image_hashes}

    def find(path: str) -> str:
        while parent[path] != path:
            parent[path] = parent[parent[path]]
            path = parent[path]
        return path

    def union(left: str, right: str) -> None:
        root_left, root_right = find(left), find(right)
        if root_left != root_right:
            parent[max(root_left, root_right)] = min(root_left, root_right)

    for pair in report["duplicates"]["near_cross_split_candidates_dhash_hamming_le_4"]:
        union(pair["left"], pair["right"])
    components: dict[str, list[str]] = defaultdict(list)
    for path in sorted(parent):
        components[find(path)].append(path)
    class_names = report["dataset"]["names_order"]
    split_counts = {split: Counter() for split in SPLITS}
    rows = []
    paired_components = 0
    moved_images = 0
    for members in sorted(components.values(), key=lambda group: group[0]):
        source_counts = Counter(path.split("/", maxsplit=1)[0] for path in members)
        destination = max(SPLITS, key=lambda split: (source_counts[split], -SPLITS.index(split)))
        group_digest = hashlib.sha256("\n".join(members).encode()).hexdigest()[:12]
        group_id = f"near-{group_digest}" if len(members) > 1 else f"single-{image_hashes[members[0]][:12]}"
        if len(members) > 1:
            paired_components += 1
        for relative in members:
            source_split = relative.split("/", maxsplit=1)[0]
            if source_split != destination:
                moved_images += 1
            label_path = root / source_split / "labels" / f"{Path(relative).stem}.txt"
            for line in label_path.read_text(encoding="utf-8").splitlines() if label_path.exists() else ():
                if line.strip():
                    class_id = int(line.split()[0])
                    split_counts[destination][class_names[class_id]] += 1
            rows.append(
                {
                    "image": relative,
                    "source_split": source_split,
                    "candidate_split": destination,
                    "group_id": group_id,
                    "group_size": len(members),
                    "evidence": (
                        "dHash-near-duplicate-connected-component"
                        if len(members) > 1
                        else "single-image-no-candidate-edge"
                    ),
                    "human_group_confirmation": "pending",
                }
            )
    output.mkdir(parents=True)
    with (output / "group-split-candidate.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    summary = {
        "source_archive_sha256": report["archive"]["sha256"],
        "images": len(rows),
        "near_duplicate_components": paired_components,
        "images_moved_to_keep_candidate_components_together": moved_images,
        "candidate_split_image_counts": dict(Counter(row["candidate_split"] for row in rows)),
        "class_instances_by_candidate_split": {split: dict(split_counts[split]) for split in SPLITS},
        "physical_part_or_capture_provenance_verified": False,
        "human_signoff": "pending",
        "decision": "NO-GO / manifest proposal only; source files and annotations unchanged",
    }
    (output / "group-split-candidate.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
