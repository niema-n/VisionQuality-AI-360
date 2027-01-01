"""Index of the images that are relevant to Bolt, Nut, Screw and Washer across the local, harmonised sources.

  relevance_index.py --source KEY=DIR [--source ...] [--groups KEY=groups.csv] --out DIR
DIR is a folder written by harmonize_source.py (or harmonize_mvtec.py hbb): images/, labels/, quarantine.csv.
KEY is a source of external_sources.json. Writes <out>/relevance_index.csv, one row per image, and
<out>/relevance_summary.json. Nothing is copied or modified.

Status of a row: `usable` (the source decision allows use, and the image is not quarantined), `quarantined` (the source
is allowed but the image is held, with its reason) or `blocked_source` (the source is NO_GO or HOLD: listed so that it
is visible, never selectable). `single_object` marks images with exactly one box, the ones a guided capture or a
technical pilot can imitate. Counts per class are images that contain the class, not boxes.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import merge_sources as ms  # noqa: E402

ADMISSIBLE = {"GO", "GO_CONDITIONAL", "GO_ACADEMIC"}
FIELDS = ["source", "image", "status", "reason", "decision", "classes", "boxes", "single_object", "width", "height",
          "group_id", "path"]  # fmt: skip


def read_csv(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def index_source(key: str, root: Path, decision: str, groups: dict[str, str]) -> list[dict]:
    blocked = decision not in ADMISSIBLE
    quarantine_file = next((p for p in (root / "quarantine.csv", root.parent / "quarantine.csv") if p.is_file()), None)
    held = {r["image"]: r.get("reason") or f"{r.get('unresolved_boxes', '?')} unresolved boxes"
            for r in read_csv(quarantine_file)} if quarantine_file else {}  # fmt: skip
    rows = []
    for folder, quarantined in ((root / "images", False), (root / "quarantine" / "images", True),
                                (root.parent / "quarantine" / "images", True)):  # fmt: skip
        if not folder.is_dir():
            continue
        for image in sorted(p for p in folder.iterdir() if p.suffix.lower() in ms.IMAGE_SUFFIXES):
            label = root / "labels" / (image.stem + ".txt")
            text = label.read_text(encoding="utf-8") if label.is_file() else ""
            lines = [ln.split() for ln in text.splitlines() if ln.strip()]
            counts = Counter(ms.CANON[int(f[0])] for f in lines)
            width, height = ms.image_size(image)
            status = "blocked_source" if blocked else "quarantined" if quarantined else "usable"
            rows.append({
                "source": key, "image": image.name, "status": status,
                "reason": held.get(image.name, "") if quarantined else (f"source decision {decision}" * blocked),
                "decision": decision, "classes": ";".join(f"{c}:{n}" for c, n in sorted(counts.items())),
                "boxes": sum(counts.values()), "single_object": sum(counts.values()) == 1, "width": width,
                "height": height, "group_id": groups.get(image.name, ""), "path": image.as_posix(),
            })  # fmt: skip
    return rows


def summarise(rows: list[dict], anomaly: dict[str, int] | None = None) -> dict:
    per_class: dict = {c: {"usable_images": 0, "single_object_usable": 0, "by_source": Counter(), "blocked_images": 0}
                       for c in ms.CANON}  # fmt: skip
    status = Counter()
    for row in rows:
        status[(row["source"], row["status"])] += 1
        for item in filter(None, row["classes"].split(";")):
            klass = item.split(":")[0]
            if row["status"] == "usable":
                per_class[klass]["usable_images"] += 1
                per_class[klass]["by_source"][row["source"]] += 1
                per_class[klass]["single_object_usable"] += str(row["single_object"]) == "True"
            elif row["status"] == "blocked_source":
                per_class[klass]["blocked_images"] += 1
    for value in per_class.values():
        value["by_source"] = dict(value["by_source"])
    sources: dict = defaultdict(dict)
    for (source, state), count in sorted(status.items()):
        sources[source][state] = count
    return {"per_class": per_class, "per_source_status": dict(sources), "rows": len(rows),
            "anomaly_datasets_untouched": anomaly or {}}  # fmt: skip


def anomaly_counts(root: Path) -> dict[str, int]:
    """Image counts of the MVTec AD folders: preserved for anomaly detection, never selected here."""
    return {d: sum(1 for p in (root / d).rglob("*") if p.suffix.lower() in ms.IMAGE_SUFFIXES)
            for d in ("bottle", "metal_nut", "screw") if (root / d).is_dir()}  # fmt: skip


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--source", action="append", required=True, metavar="KEY=DIR")
    parser.add_argument("--groups", action="append", default=[], metavar="KEY=CSV")
    parser.add_argument("--datasets", type=Path, help="datasets folder, to count the anomaly folders")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        registry = ms.load_sources()
        group_files = {k: Path(f) for k, _, f in (g.partition("=") for g in args.groups)}
        rows = []
        for item in args.source:
            key, _, folder = item.partition("=")
            decision = registry[key]["decision"]["status"]
            groups = {r["image"]: r["group_id"] for r in read_csv(group_files[key])} if key in group_files else {}
            rows += index_source(key, Path(folder), decision, groups)
        args.out.mkdir(parents=True, exist_ok=True)
        with (args.out / "relevance_index.csv").open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(rows)
        summary = summarise(rows, anomaly_counts(args.datasets) if args.datasets else None)
        (args.out / "relevance_summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    except (OSError, KeyError, ValueError, ms.MergeError) as error:
        print(f"refused: {error}", file=sys.stderr)
        return 2
    print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
