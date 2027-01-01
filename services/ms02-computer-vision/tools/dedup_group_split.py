"""Deduplicate, group and split a fasteners image set so that no group crosses train/valid/test.

Three steps, each with a reviewable CSV:
  analyze  fingerprint every image (SHA-256 and 64-bit difference hash), merge exact and near duplicates into
           groups with union-find, write groups.csv (image, class, sha256, dhash, group_id, group_size, evidence).
           An optional --provenance CSV (image,source_group) merges images that the data provider says come from
           the same physical part, scene or render batch.
  assign   split whole groups into train/valid/test, stratified by class, deterministic for a seed; fails loudly if a
           class cannot appear in every split, writes assignments.csv (image, split, group_id).
  check    independent leakage audit of an assignments CSV against its groups CSV and against a held-out set.

Group membership is a leakage-reduction proxy, not proof of independent physical parts. Requires Pillow for analyze.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import random
import sys
from array import array
from collections import Counter, defaultdict
from operator import mul
from pathlib import Path

SPLITS = ("train", "valid", "test")
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg"}


class ProtocolError(ValueError):
    """The data cannot satisfy the split protocol."""


def dhash(path: Path) -> int:
    from PIL import Image  # noqa: PLC0415 - only the analyze step needs imaging

    with Image.open(path) as image:
        pixels = list(image.convert("L").resize((9, 8), Image.Resampling.LANCZOS).tobytes())
    bits = 0
    for row in range(8):
        for column in range(8):
            bits = (bits << 1) | (pixels[row * 9 + column] > pixels[row * 9 + column + 1])
    return bits


def dhash_invariant(path: Path) -> int:
    """Smallest difference hash over the 8 flips and quarter turns: a mirrored or rotated copy gets the same value.

    Roboflow exports often hold augmented copies (flip, 90 degree turn) of one photo; the plain hash misses them.
    The image is reduced to a square once, then the eight orientations of that small square are hashed."""
    from PIL import Image  # noqa: PLC0415

    with Image.open(path) as image:
        small = image.convert("L").resize((72, 72), Image.Resampling.LANCZOS)
    best = None
    for flipped in (small, small.transpose(Image.Transpose.FLIP_LEFT_RIGHT)):
        for turns in range(4):
            view = flipped.rotate(90 * turns)
            pixels = list(view.resize((9, 8), Image.Resampling.LANCZOS).tobytes())
            bits = 0
            for row in range(8):
                for column in range(8):
                    bits = (bits << 1) | (pixels[row * 9 + column] > pixels[row * 9 + column + 1])
            best = bits if best is None else min(best, bits)
    return best


def orientation_vectors(path: Path, side: int = 16) -> list[array]:
    """The image reduced to side x side grey, in the 8 flips and quarter turns, each centred and scaled to unit length.

    The dot product of two vectors is their Pearson correlation. A flat image gives zero vectors (no correlation)."""
    from PIL import Image  # noqa: PLC0415

    with Image.open(path) as image:
        small = image.convert("L").resize((72, 72), Image.Resampling.LANCZOS)
    views = []
    for flipped in (small, small.transpose(Image.Transpose.FLIP_LEFT_RIGHT)):
        for turns in range(4):
            values = [float(v) for v in flipped.rotate(90 * turns).resize((side, side), Image.Resampling.BOX).tobytes()]
            mean = sum(values) / len(values)
            centred = [v - mean for v in values]
            norm = sum(v * v for v in centred) ** 0.5
            views.append(array("f", [v / norm for v in centred] if norm else [0.0] * len(values)))
    return views


def correlation(left: array, right: array) -> float:
    return sum(map(mul, left, right))


def hamming(left: int, right: int) -> int:
    return (left ^ right).bit_count()


class Groups:
    def __init__(self, items):
        self.parent = {item: item for item in items}

    def find(self, item):
        while self.parent[item] != item:
            self.parent[item] = self.parent[self.parent[item]]
            item = self.parent[item]
        return item

    def union(self, left, right):
        a, b = self.find(left), self.find(right)
        if a != b:
            self.parent[max(a, b)] = min(a, b)


def class_of(name: str) -> str:
    """Class from the converted file name `<class>_<stem>_<sha8>.<ext>`; falls back to the parent folder."""
    return name.rsplit("/", 1)[-1].split("_", 1)[0].lower()


def labels_from_export(root: Path) -> dict[str, str]:
    """Image path (relative to root) -> class, read from Edge Impulse `bounding_boxes.labels` files if present."""
    classes: dict[str, str] = {}
    for label_file in sorted(root.rglob("bounding_boxes.labels")):
        for entry in json.loads(label_file.read_text(encoding="utf-8")).get("files", []):
            boxes = entry.get("boundingBoxes") or []
            label = boxes[0]["label"] if boxes else (entry.get("label") or {}).get("label")
            if label:
                target = (label_file.parent / entry["path"]).resolve()
                classes[target.relative_to(root.resolve()).as_posix()] = label.strip().lower()
    return classes


def analyze(
    root: Path,
    *,
    max_hamming: int = 6,
    provenance: dict[str, str] | None = None,
    classes: dict[str, str] | None = None,
    invariant: bool = False,
    confirm: float | None = None,
) -> list[dict]:
    images = sorted(p for p in root.rglob("*") if p.suffix.lower() in IMAGE_SUFFIXES)
    if not images:
        raise ProtocolError(f"no images under {root}")
    names = [p.relative_to(root).as_posix() for p in images]
    digests = {n: hashlib.sha256(p.read_bytes()).hexdigest() for n, p in zip(names, images, strict=True)}
    hasher = dhash_invariant if invariant else dhash
    hashes = {n: hasher(p) for n, p in zip(names, images, strict=True)}
    groups, evidence = Groups(names), defaultdict(set)
    first_seen: dict[str, str] = {}
    for n in names:
        if digests[n] in first_seen:
            groups.union(first_seen[digests[n]], n)
            evidence[n].add("exact")
            evidence[first_seen[digests[n]]].add("exact")
        else:
            first_seen[digests[n]] = n
    views = {n: orientation_vectors(p) for n, p in zip(names, images, strict=True)} if confirm is not None else {}
    for i, left in enumerate(names):
        for right in names[i + 1 :]:
            if hamming(hashes[left], hashes[right]) <= max_hamming:
                if confirm is not None:
                    base = views[left][0]
                    if max(correlation(base, view) for view in views[right]) < confirm:
                        continue  # a look-alike background, not a copy
                groups.union(left, right)
                evidence[left].add("near")
                evidence[right].add("near")
    for left_group, members in _provenance_members(provenance or {}).items():
        for other in members[1:]:
            if members[0] in digests and other in digests:
                groups.union(members[0], other)
                evidence[members[0]].add("provenance:" + left_group)
                evidence[other].add("provenance:" + left_group)
    sizes = Counter(groups.find(n) for n in names)
    rows = []
    for n in names:
        root_name = groups.find(n)
        rows.append(
            {
                "image": n,
                "class": (classes or {}).get(n) or class_of(n),
                "sha256": digests[n],
                "dhash": f"{hashes[n]:016x}",
                **({"dhash_inv": f"{hashes[n]:016x}"} if invariant else {}),
                "group_id": "g-" + hashlib.sha256(root_name.encode()).hexdigest()[:12],
                "group_size": sizes[root_name],
                "evidence": "+".join(sorted(evidence[n])) or "single",
            }
        )
    return rows


def _provenance_members(provenance: dict[str, str]) -> dict[str, list[str]]:
    members: dict[str, list[str]] = defaultdict(list)
    for image, source in sorted(provenance.items()):
        members[source].append(image)
    return members


def assign(rows: list[dict], ratios: tuple[float, float, float] = (0.7, 0.15, 0.15), seed: int = 42) -> list[dict]:
    """Assign whole groups to splits, balancing each class; no group is ever split."""
    if abs(sum(ratios) - 1) > 1e-6 or min(ratios) <= 0:
        raise ProtocolError("ratios must be positive and sum to 1")
    by_group: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        by_group[row["group_id"]].append(row)
    classes = sorted({row["class"] for row in rows})
    totals = {c: sum(1 for r in rows if r["class"] == c) for c in classes}
    group_class = {g: Counter(r["class"] for r in members).most_common(1)[0][0] for g, members in by_group.items()}
    load = {s: Counter() for s in SPLITS}
    chosen: dict[str, str] = {}
    order = sorted(by_group, key=lambda g: (group_class[g], -len(by_group[g]), g))
    random.Random(seed).shuffle(order)
    order.sort(key=lambda g: (group_class[g], -len(by_group[g])))
    for group in order:
        members = by_group[group]
        counts = Counter(r["class"] for r in members)

        def deficit(split, counts=counts):
            return sum((totals[c] * ratios[SPLITS.index(split)] - load[split][c]) * n for c, n in counts.items())

        best = max(SPLITS, key=lambda s: (deficit(s), -SPLITS.index(s)))
        chosen[group] = best
        load[best].update(counts)
    for c in classes:
        empty = [s for s in SPLITS if load[s][c] == 0]
        if empty:
            raise ProtocolError(f"class {c!r} has too few independent groups to appear in {empty}; collect more data")
    return [{"image": r["image"], "split": chosen[r["group_id"]], "group_id": r["group_id"]} for r in rows]


def leakage_report(groups: list[dict], assignments: list[dict], heldout_sha256: set[str] | None = None) -> dict:
    split_of = {a["image"]: a["split"] for a in assignments}
    problems: dict[str, list] = {
        "group_crosses_splits": [],
        "exact_duplicate_across_splits": [],
        "unassigned": [],
        "heldout_overlap": [],
    }
    by_group, by_sha = defaultdict(set), defaultdict(set)
    for row in groups:
        if row["image"] not in split_of:
            problems["unassigned"].append(row["image"])
            continue
        by_group[row["group_id"]].add(split_of[row["image"]])
        by_sha[row["sha256"]].add(split_of[row["image"]])
        if heldout_sha256 and row["sha256"] in heldout_sha256:
            problems["heldout_overlap"].append(row["image"])
    problems["group_crosses_splits"] = sorted(g for g, s in by_group.items() if len(s) > 1)
    problems["exact_duplicate_across_splits"] = sorted(h for h, s in by_sha.items() if len(s) > 1)
    counts = Counter()
    classes = {row["image"]: row["class"] for row in groups}
    for image, split in split_of.items():
        counts[split, classes.get(image, "?")] += 1
    return {
        "ok": not any(problems.values()),
        "problems": problems,
        "images_per_split_and_class": {f"{s}/{c}": n for (s, c), n in sorted(counts.items())},
    }


def read_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def write_csv(path: Path, rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("analyze")
    one.add_argument("--images", type=Path, required=True)
    one.add_argument("--out", type=Path, required=True)
    one.add_argument("--max-hamming", type=int, default=6)
    one.add_argument("--provenance", type=Path, help="CSV image,source_group from the data provider")
    one.add_argument("--invariant", action="store_true", help="also group mirrored and rotated copies")
    one.add_argument("--confirm", type=float, metavar="T",
                     help="join a near pair only if the pixel correlation (best of 8 orientations) reaches T")
    two = commands.add_parser("assign")
    two.add_argument("--groups", type=Path, required=True)
    two.add_argument("--out", type=Path, required=True)
    two.add_argument("--ratios", default="0.7,0.15,0.15")
    two.add_argument("--seed", type=int, default=42)
    three = commands.add_parser("check")
    three.add_argument("--groups", type=Path, required=True)
    three.add_argument("--assignments", type=Path, required=True)
    three.add_argument(
        "--heldout-sha256", type=Path, help="text file of SHA-256 digests of the independent validation set"
    )
    args = parser.parse_args()
    try:
        if args.command == "analyze":
            provenance = {r["image"]: r["source_group"] for r in read_csv(args.provenance)} if args.provenance else None
            rows = analyze(
                args.images,
                max_hamming=args.max_hamming,
                provenance=provenance,
                classes=labels_from_export(args.images),
                invariant=args.invariant,
                confirm=args.confirm,
            )
            write_csv(args.out, rows)
            print(
                f"{len(rows)} images, {len({r['group_id'] for r in rows})} groups, "
                f"{sum(1 for r in rows if r['group_size'] > 1)} images in multi-image groups"
            )
        elif args.command == "assign":
            ratios = tuple(float(v) for v in args.ratios.split(","))
            result = assign(read_csv(args.groups), ratios, args.seed)  # type: ignore[arg-type]
            write_csv(args.out, result)
            print(dict(Counter(r["split"] for r in result)))
        else:
            held = set(args.heldout_sha256.read_text().split()) if args.heldout_sha256 else None
            report = leakage_report(read_csv(args.groups), read_csv(args.assignments), held)
            print(report)
            return 0 if report["ok"] else 1
    except (ProtocolError, OSError, KeyError, ValueError) as error:
        print(f"refused: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
