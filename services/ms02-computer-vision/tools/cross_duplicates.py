"""Find duplicates inside and between datasets from the groups.csv files of dedup_group_split.py analyze.

  cross_duplicates.py --groups mvtec=a/groups.csv --groups arg=b/groups.csv [--max-hamming 6] --out report.csv
                      [--root mvtec=DIR --root arg=DIR --confirm 0.9]
Per source: images, multi-image groups, exact duplicates. Between every pair of sources: byte-identical files and
perceptually near images (64-bit difference-hash distance up to --max-hamming), written one pair per row with the
distance so that a person can look at them. Without --root it reads CSVs only (standard library).

A difference hash of a plain background (a bolt on white paper) is nearly the same for different photos, so near pairs
overcount. With --root NAME=DIR (the folder the groups.csv paths are relative to) and --confirm T, each near pair is
re-checked on the pixels: the 32x32 grey images are compared by Pearson correlation under the 8 flips and quarter turns,
and a pair counts as `confirmed` only when the best correlation reaches T (needs Pillow). Exact pairs always count.
"""

from __future__ import annotations

import argparse
import csv
import itertools
import json
import sys
from collections import Counter
from pathlib import Path


def read(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def summary(rows: list[dict]) -> dict:
    groups = Counter(r["group_id"] for r in rows)
    return {"images": len(rows), "groups": len(groups), "images_in_multi_image_groups": sum(n for n in groups.values() if n > 1),  # noqa: E501
            "exact_duplicate_rows": sum(1 for r in rows if "exact" in r["evidence"])}  # fmt: skip


def compare(left: list[dict], right: list[dict], max_hamming: int) -> list[dict]:
    """Pairs of near or identical images; uses the flip/rotation-invariant hash when both sides have it."""
    key = "dhash_inv" if all("dhash_inv" in r for r in left + right) else "dhash"
    pairs = []
    for a in left:
        ha = int(a[key], 16)
        for b in right:
            distance = (ha ^ int(b[key], 16)).bit_count()
            exact = a["sha256"] == b["sha256"]
            if exact or distance <= max_hamming:
                pairs.append({"left": a["image"], "right": b["image"], "exact": exact, "dhash_distance": distance})
    return pairs


def pixels(path: Path) -> list[list[float]]:
    """The 32x32 grey image under the 8 flips and quarter turns, each as a flat list of floats."""
    from PIL import Image  # noqa: PLC0415

    with Image.open(path) as image:
        small = image.convert("L").resize((32, 32))
    views = []
    for flipped in (small, small.transpose(Image.Transpose.FLIP_LEFT_RIGHT)):
        views += [[float(v) for v in flipped.rotate(90 * turns).tobytes()] for turns in range(4)]
    return views


def correlation(a: list[float], b: list[float]) -> float:
    n = len(a)
    ma, mb = sum(a) / n, sum(b) / n
    da, db = [v - ma for v in a], [v - mb for v in b]
    denominator = (sum(v * v for v in da) * sum(v * v for v in db)) ** 0.5
    return sum(x * y for x, y in zip(da, db, strict=True)) / denominator if denominator else 0.0


def best_correlation(left: Path, right: Path) -> float:
    base = pixels(left)[0]
    return max(correlation(base, view) for view in pixels(right))


def confirm(pairs: list[dict], roots: dict[str, Path], threshold: float) -> None:
    """Add `ncc` and `confirmed` to each pair, in place."""
    for pair in pairs:
        if pair["exact"]:
            pair["ncc"], pair["confirmed"] = 1.0, True
            continue
        left, right = roots[pair["left_source"]] / pair["left"], roots[pair["right_source"]] / pair["right"]
        pair["ncc"] = round(best_correlation(left, right), 4)
        pair["confirmed"] = pair["ncc"] >= threshold


def cross_report(sources: dict[str, list[dict]], max_hamming: int = 6, roots: dict[str, Path] | None = None,
                 threshold: float | None = None) -> dict:  # fmt: skip
    report = {"sources": {name: summary(rows) for name, rows in sources.items()}, "between": {}, "pairs": []}
    for (n1, r1), (n2, r2) in itertools.combinations(sources.items(), 2):
        pairs = [{"left_source": n1, "right_source": n2, **p} for p in compare(r1, r2, max_hamming)]
        entry = {"pairs": len(pairs), "exact": sum(1 for p in pairs if p["exact"])}
        if roots and threshold is not None:
            confirm(pairs, roots, threshold)
            entry["confirmed"] = sum(1 for p in pairs if p["confirmed"])
        report["between"][f"{n1}|{n2}"] = entry
        report["pairs"] += pairs
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--groups", action="append", required=True, metavar="NAME=CSV")
    parser.add_argument("--max-hamming", type=int, default=6)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--root", action="append", default=[], metavar="NAME=DIR",
                        help="image folder the paths of that source's groups.csv are relative to")
    parser.add_argument("--confirm", type=float, metavar="T", help="pixel correlation needed to confirm a near pair")
    args = parser.parse_args()
    try:
        sources = {}
        for item in args.groups:
            name, _, path = item.partition("=")
            sources[name] = read(Path(path))
        if len(sources) < 2:
            raise ValueError("give at least two --groups to compare")
        roots = {n: Path(d) for n, _, d in (r.partition("=") for r in args.root)}
        if args.confirm is not None and set(roots) < set(sources):
            raise ValueError("--confirm needs a --root for every source")
        report = cross_report(sources, args.max_hamming, roots, args.confirm)
    except (OSError, ValueError, KeyError) as error:
        print(f"refused: {error}", file=sys.stderr)
        return 2
    with args.out.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=["left_source", "right_source", "left", "right", "exact", "dhash_distance", "ncc", "confirmed"],
            restval="",
        )
        writer.writeheader()
        writer.writerows(report["pairs"])
    print(json.dumps({k: report[k] for k in ("sources", "between")}, indent=1))
    key = "confirmed" if args.confirm is not None else "pairs"
    return 1 if any(v[key] for v in report["between"].values()) else 0


if __name__ == "__main__":
    sys.exit(main())
