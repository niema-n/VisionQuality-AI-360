"""Statistics of a planned or built dataset: images and boxes per class, source and partition, plus group balance.

  dataset_stats.py --source NAME=DIR ... --assignments assignments.csv [--groups groups.csv] [--md out.md]
Same inputs as assemble_yolo.py, so the numbers describe exactly what a bundle would contain; nothing is written
except the optional Markdown table. Reports the warnings that matter for the project's evaluation policy: a class with
no box, a class absent from valid or test, valid or test images that do not come from the source `webcam`, and a group
that crosses partitions.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import assemble_yolo as ay  # noqa: E402


def stats(sources: dict[str, Path], assignments: dict[str, str], groups: dict[str, str] | None = None) -> dict:
    boxes: dict = defaultdict(Counter)  # (source, split) -> class counts
    images: Counter = Counter()
    group_splits: dict[str, set[str]] = defaultdict(set)
    group_ids: dict[tuple, set[str]] = defaultdict(set)
    for name, root in sources.items():
        for image in sorted((root / "images").iterdir()):
            key = f"{name}/{image.name}" if len(sources) > 1 else image.name
            split = assignments.get(key)
            if split is None:
                continue
            images[(name, split)] += 1
            label = root / "labels" / (image.stem + ".txt")
            for line in label.read_text(encoding="utf-8").splitlines() if label.is_file() else []:
                if line.strip():
                    boxes[(name, split)][ay.CLASSES[int(line.split()[0])]] += 1
            if groups and key in groups:
                group_splits[groups[key]].add(split)
                group_ids[(name, split)].add(groups[key])
    unknown = sorted(set(assignments) - {f"{n}/{p.name}" if len(sources) > 1 else p.name
                                         for n, r in sources.items() for p in (r / "images").iterdir()})  # fmt: skip
    table = [{"source": n, "split": s, "images": images[(n, s)], "groups": len(group_ids[(n, s)]) or None,
              **{c: boxes[(n, s)][c] for c in ay.CLASSES}} for n, s in sorted(images)]  # fmt: skip
    totals = {c: sum(boxes[k][c] for k in boxes) for c in ay.CLASSES}
    warnings = [f"no {c} box in any source" for c in ay.CLASSES if not totals[c]]
    for split in ("valid", "test"):
        present = {c for (n, s), counter in boxes.items() if s == split for c in counter if counter[c]}
        warnings += [f"{c} is absent from {split}" for c in ay.CLASSES if c not in present and totals[c]]
        foreign = sorted({n for (n, s), v in images.items() if s == split and v and n != "webcam"})
        warnings += [f"{split} contains images of non-webcam source(s) {foreign}"] * bool(foreign)
    crossing = [g for g, splits in group_splits.items() if len(splits) > 1]
    warnings += [f"{len(crossing)} group(s) cross partitions"] * bool(crossing)
    warnings += [f"{len(unknown)} assigned images do not exist"] * bool(unknown)
    return {"rows": table, "total_boxes": totals, "total_images": sum(images.values()), "warnings": warnings}


def markdown(report: dict) -> str:
    head = ["source", "split", "images", "groups", *ay.CLASSES]
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for row in report["rows"]:
        lines.append("| " + " | ".join("" if row.get(h) is None else str(row[h]) for h in head) + " |")
    totals = " | ".join(str(report["total_boxes"][c]) for c in ay.CLASSES)
    lines.append(f"| **total** | | {report['total_images']} | | {totals} |")
    return "\n".join(lines + ["", *[f"- WARNING: {w}" for w in report["warnings"]]])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--source", action="append", required=True, metavar="NAME=DIR")
    parser.add_argument("--assignments", type=Path, required=True)
    parser.add_argument("--groups", type=Path)
    parser.add_argument("--md", type=Path)
    args = parser.parse_args()
    try:
        sources = {n: Path(d) for n, _, d in (s.partition("=") for s in args.source)}
        report = stats(sources, ay.read_assignments(args.assignments), ay.read_groups(args.groups))
    except (ay.AssembleError, OSError, KeyError, ValueError) as error:
        print(f"refused: {error}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=1))
    if args.md:
        args.md.write_text(markdown(report) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
