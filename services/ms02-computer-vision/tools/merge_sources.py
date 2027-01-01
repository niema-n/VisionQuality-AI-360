"""Inventory, map and partition external fastener datasets without training anything.

Standard library only. Works on datasets the operator has downloaded manually and decided to use.
  inventory  <source_id> <path>   classes, boxes, polygon rows and image sizes of a YOLO folder or COCO json, plus
                                  the taxonomy check against tools/external_sources.json (unmapped or TO_CONFIRM block)
  plan       <source_id> <path>   what a merge would keep or drop per canonical class and why; writes nothing else
  partition  --groups G --webcam-prefix P --out A   assignments: external images are train only, webcam groups are
                                  split by whole group, an external image that shares a duplicate group with a webcam
                                  image is dropped so evaluation stays independent (also written to a drop list)
Taxonomy rule used: a bolt is a fastener normally used with a nut (ISO 4014 hexagon bolts are partially threaded); a
screw threads into a tapped hole or material (ISO 4017 hexagon screws are fully threaded); a washer is a flat or
spring ring; labels that cannot be decided stay unmapped.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import struct
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
CANON = ["Bolt", "Nut", "Screw", "Washer"]
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg"}


class MergeError(ValueError):
    """The source cannot be mapped or merged without guessing."""


def load_sources(path: Path = HERE / "external_sources.json") -> dict:
    return json.loads(path.read_text(encoding="utf-8"))["sources"]


def image_size(path: Path) -> tuple[int, int]:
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
                return (
                    int.from_bytes(data[position + 7 : position + 9], "big"),
                    int.from_bytes(data[position + 5 : position + 7], "big"),
                )
            position += 2 + int.from_bytes(data[position + 2 : position + 4], "big")
    raise MergeError(f"unsupported image: {path}")


def obb_to_hbb(cx: float, cy: float, w: float, h: float, angle: float) -> tuple[float, float, float, float]:
    """Axis-aligned (cx, cy, w, h) enclosing an oriented box with the angle in radians."""
    c, s = abs(math.cos(angle)), abs(math.sin(angle))
    return cx, cy, w * c + h * s, w * s + h * c


def read_names(root: Path) -> list[str]:
    text = (root / "data.yaml").read_text(encoding="utf-8")
    for line in text.splitlines():
        if line.startswith("names:") and "[" in line:
            return [n.strip().strip("'\"") for n in line.split("[", 1)[1].rsplit("]", 1)[0].split(",") if n.strip()]
    names, capture = {}, False
    for line in text.splitlines():
        if line.startswith("names:"):
            capture = True
            continue
        if capture and line.strip().startswith("-"):
            names[len(names)] = line.strip()[1:].strip().strip("'\"")
        elif capture and ":" in line and line.startswith((" ", "\t")):
            key, value = line.split(":", 1)
            names[int(key.strip())] = value.strip().strip("'\"")
        elif capture and line.strip() and not line.startswith((" ", "\t", "-")):
            break
    if not names:
        raise MergeError(f"no class names in {root / 'data.yaml'}")
    return [names[i] for i in sorted(names)]


def yolo_items(root: Path):
    """Yield (image, split, [(class_name, cx, cy, w, h)], polygon_rows) for a Roboflow or Ultralytics layout."""
    names = read_names(root)
    for image in sorted(p for p in root.rglob("*") if p.suffix.lower() in IMAGE_SUFFIXES):
        parts = image.relative_to(root).parts
        if "images" not in parts:
            continue
        i = parts.index("images")
        split = parts[i + 1] if i + 2 < len(parts) else parts[0]
        label = root.joinpath(*parts[:i], "labels", *parts[i + 1 :]).with_suffix(".txt")
        boxes, polygons = [], 0
        if label.is_file():
            for line in label.read_text(encoding="utf-8").splitlines():
                f = line.split()
                if len(f) == 5:
                    boxes.append((names[int(f[0])], *(float(v) for v in f[1:])))
                elif len(f) > 5 and len(f) % 2 == 1:
                    xs, ys = [float(v) for v in f[1::2]], [float(v) for v in f[2::2]]
                    polygons += 1
                    boxes.append((names[int(f[0])], (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2,
                                  max(xs) - min(xs), max(ys) - min(ys)))  # fmt: skip
        yield image, split, boxes, polygons


def coco_items(json_path: Path, images_dir: Path):
    """Yield items from a COCO file; 5-value boxes are MVTec oriented boxes (row, col, w, h, phi in radians)."""
    data = json.loads(json_path.read_text(encoding="utf-8"))
    names = {c["id"]: c["name"] for c in data["categories"]}
    grouped: dict[int, list] = defaultdict(list)
    for a in data["annotations"]:
        grouped[a["image_id"]].append(a)
    for im in sorted(data["images"], key=lambda x: x["id"]):
        width, height = im["width"], im["height"]
        boxes = []
        for a in grouped[im["id"]]:
            b = a["bbox"]
            if len(b) == 5:  # MVTec README: (row, col, width, height, phi) with width along the orientation
                cx, cy, w, h = obb_to_hbb(b[1], b[0], b[2], b[3], b[4])
            else:
                cx, cy, w, h = b[0] + b[2] / 2, b[1] + b[3] / 2, b[2], b[3]
            x1, y1, x2, y2 = max(0, cx - w / 2), max(0, cy - h / 2), min(width, cx + w / 2), min(height, cy + h / 2)
            boxes.append((names[a["category_id"]], (x1 + x2) / 2 / width, (y1 + y2) / 2 / height,
                          (x2 - x1) / width, (y2 - y1) / height))  # fmt: skip
        yield images_dir / im["file_name"], "all", boxes, 0


def coco_split_items(root: Path):
    """Roboflow COCO export: <split>/_annotations.coco.json next to the split's images, boxes as [x, y, w, h] pixels."""
    for split in ("train", "valid", "test"):
        file = root / split / "_annotations.coco.json"
        if not file.is_file():
            continue
        data = json.loads(file.read_text(encoding="utf-8"))
        names = {c["id"]: c["name"] for c in data["categories"]}
        grouped: dict[int, list] = defaultdict(list)
        for a in data["annotations"]:
            grouped[a["image_id"]].append(a)
        for im in sorted(data["images"], key=lambda x: x["id"]):
            width, height = im["width"], im["height"]
            boxes = []
            for a in grouped[im["id"]]:
                x, y, w, h = a["bbox"]
                cx, cy = (x + w / 2) / width, (y + h / 2) / height
                boxes.append((names[a["category_id"]], cx, cy, w / width, h / height))
            yield root / split / im["file_name"], split, boxes, 0


def items_for(source: dict, path: Path):
    if source["format"] == "yolo":
        return yolo_items(path)
    if source["format"] == "coco_splits":
        return coco_split_items(path)
    return coco_items(path / "mvtec_screws.json", path / "images")


def map_class(source: dict, name: str) -> str | None:
    mapping = source["class_mapping"]
    key = name.strip().lower()
    for candidate, target in mapping.items():
        if candidate.lower() == key:
            if target == "AMBIGUOUS":
                return "AMBIGUOUS"
            if target == "TO_CONFIRM":
                raise MergeError(f"class {name!r} is TO_CONFIRM: decide it visually and edit external_sources.json")
            return target
    raise MergeError(f"class {name!r} has no entry in the mapping of {source['name']}")


def plan(source: dict, path: Path) -> dict:
    excluded = {c.lower() for c in source.get("exclude_images_with_classes", [])}
    kept: Counter = Counter()
    dropped: Counter = Counter()
    images = Counter()
    for _image, _split, boxes, _poly in items_for(source, path):
        names = {b[0].lower() for b in boxes}
        if names & excluded:
            images["excluded_image"] += 1
            dropped.update(map_class(source, b[0]) or b[0] for b in boxes)
            continue
        mapped = [map_class(source, b[0]) for b in boxes]
        useful = [m for m in mapped if m]
        images["kept_with_boxes" if useful else "kept_empty"] += 1
        kept.update(useful)
    return {"images": dict(images), "kept_boxes_per_class": {c: kept[c] for c in CANON}, "dropped_boxes": dict(dropped)}


def inventory(source: dict, path: Path) -> dict:
    classes: Counter = Counter()
    sizes, images, polygons = [], 0, 0
    for image, _split, boxes, poly in items_for(source, path):
        images += 1
        polygons += poly
        classes.update(b[0] for b in boxes)
        if image.is_file():
            sizes.append(min(image_size(image)))
    problems = []
    for name in classes:
        try:
            map_class(source, name)
        except MergeError as error:
            problems.append(str(error))
    expected = source.get("expected", {})
    if expected.get("images") and expected["images"] != images:
        problems.append(f"image count {images} differs from the documented {expected['images']}")
    short = {"min": min(sizes), "max": max(sizes)} if sizes else None
    return {
        "images": images,
        "classes": dict(classes),
        "polygon_rows": polygons,
        "short_side_px": short,
        "problems": problems,
        "ok": not problems,
    }


def partition(groups: list[dict], webcam_prefix: str, ratios=(0.7, 0.15, 0.15), seed: int = 42):
    """External images are train only; webcam groups split whole; externals tied to a webcam group are dropped."""
    sys.path.insert(0, str(HERE))
    import dedup_group_split as protocol  # noqa: PLC0415

    by_group: dict[str, list[dict]] = defaultdict(list)
    for row in groups:
        by_group[row["group_id"]].append(row)
    webcam_rows = [r for r in groups if r["image"].startswith(webcam_prefix)]
    assignments = protocol.assign(webcam_rows, ratios, seed) if webcam_rows else []
    webcam_groups = {r["group_id"] for r in webcam_rows}
    dropped, train_external = [], []
    for row in groups:
        if row["image"].startswith(webcam_prefix):
            continue
        if row["group_id"] in webcam_groups:
            dropped.append(
                {"image": row["image"], "group_id": row["group_id"], "reason": "duplicate of a webcam image"}
            )
        else:
            train_external.append({"image": row["image"], "split": "train", "group_id": row["group_id"]})
    return assignments + train_external, dropped


def combine_groups(name: str, rows: list[dict], labels: Path | None = None) -> list[dict]:
    """Rows of one source's groups.csv as `name/<image>` with group ids unique across sources.

    With a labels folder (YOLO, four project classes) the `class` is the image's dominant class, so that the group
    split can balance classes; images without a box get `empty`."""
    out = []
    for row in rows:
        klass = row.get("class", "")
        if labels is not None:
            label = labels / (Path(row["image"]).stem + ".txt")
            counts = Counter(CANON[int(line.split()[0])] for line in label.read_text(encoding="utf-8").splitlines()
                             if line.strip()) if label.is_file() else Counter()  # fmt: skip
            klass = counts.most_common(1)[0][0].lower() if counts else "empty"
        out.append({**row, "image": f"{name}/{row['image']}", "group_id": f"{name}:{row['group_id']}", "class": klass})
    return out


def read_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def write_csv(path: Path, rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]) if rows else ["image"])
        writer.writeheader()
        writer.writerows(rows)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("inventory", "plan"):
        c = commands.add_parser(name)
        c.add_argument("source")
        c.add_argument("path", type=Path)
    c = commands.add_parser("combine")
    c.add_argument("--groups", action="append", required=True, metavar="NAME=groups.csv")
    c.add_argument("--labels", action="append", default=[], metavar="NAME=DIR", help="YOLO labels for the class")
    c.add_argument("--out", type=Path, required=True)
    p = commands.add_parser("partition")
    p.add_argument("--groups", type=Path, required=True)
    p.add_argument("--webcam-prefix", required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    try:
        if args.command == "combine":
            labels = {n: Path(d) for n, _, d in (x.partition("=") for x in args.labels)}
            combined = []
            for item in args.groups:
                name, _, csv_path = item.partition("=")
                combined += combine_groups(name, read_csv(Path(csv_path)), labels.get(name))
            write_csv(args.out, combined)
            print(f"{len(combined)} images, {len({r['group_id'] for r in combined})} groups")
            return 0
        if args.command == "partition":
            assignments, dropped = partition(read_csv(args.groups), args.webcam_prefix, seed=args.seed)
            write_csv(args.out, assignments)
            write_csv(args.out.with_suffix(".dropped.csv"), dropped)
            print(dict(Counter(a["split"] for a in assignments)), f"dropped: {len(dropped)}")
            return 0
        source = load_sources()[args.source]
        result = inventory(source, args.path) if args.command == "inventory" else plan(source, args.path)
        print(json.dumps(result, indent=1))
        return 0 if result.get("ok", True) else 1
    except (MergeError, KeyError, OSError) as error:
        print(f"refused: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
