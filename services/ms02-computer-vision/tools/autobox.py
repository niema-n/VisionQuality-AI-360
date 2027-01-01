"""Automatic box proposals for single-part photos, with a measured accuracy: a classical alternative to Grounding DINO.

  autobox.py evaluate --source DIR [--n 300] [--seed 42] [--only-class Washer]
  autobox.py propose  --images DIR --out proposals.csv
The method needs no model and no download. For a photo of one part on a plain background it estimates the
lighting (a heavy box blur), thresholds the difference to it (Otsu on the difference, with a floor), joins nearby
pixels, erases the regions that touch the image border (paper edge, black rotation corners), keeps the region with
the best area x centrality score, tightens its box against the median of the ring around it, and adds a small
margin. The class is NOT guessed: it comes from the
part sheet (part_id -> class). Scenes with several parts, clutter or occlusion are not handled: leave them to the human.
`evaluate` measures the method on harmonised labelled data (images/, labels/ with exactly one box): IoU to the label,
share at IoU >= 0.5 / 0.75 / 0.9, and the failures, so that the method is adopted or dropped on numbers. Needs Pillow.
A proposal is a suggestion for a human reviewer, never an annotation.
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import statistics
import sys
from collections import deque
from pathlib import Path

WORK_SIDE = 160
MARGIN = 0.03
MIN_AREA = 0.002  # share of the image below which a region is noise
MAX_AREA = 0.80


def otsu(values: list[int]) -> int:
    hist = [0] * 256
    for v in values:
        hist[v] += 1
    total, best, best_t = len(values), -1.0, 0
    sum_all = sum(i * h for i, h in enumerate(hist))
    weight_b = sum_b = 0
    for t in range(256):
        weight_b += hist[t]
        if not weight_b:
            continue
        weight_f = total - weight_b
        if not weight_f:
            break
        sum_b += t * hist[t]
        between = weight_b * weight_f * (sum_b / weight_b - (sum_all - sum_b) / weight_f) ** 2
        if between > best:
            best, best_t = between, t
    return best_t


def regions(mask: list[list[bool]]) -> list[list[tuple[int, int]]]:
    h, w = len(mask), len(mask[0])
    seen = [[False] * w for _ in range(h)]
    found = []
    for y in range(h):
        for x in range(w):
            if mask[y][x] and not seen[y][x]:
                queue, cells = deque([(y, x)]), []
                seen[y][x] = True
                while queue:
                    cy, cx = queue.popleft()
                    cells.append((cy, cx))
                    for ny, nx in ((cy - 1, cx), (cy + 1, cx), (cy, cx - 1), (cy, cx + 1)):
                        if 0 <= ny < h and 0 <= nx < w and mask[ny][nx] and not seen[ny][nx]:
                            seen[ny][nx] = True
                            queue.append((ny, nx))
                found.append(cells)
    return found


def dilate(mask: list[list[bool]], radius: int) -> list[list[bool]]:
    h, w = len(mask), len(mask[0])
    rows = [[any(mask[y][max(0, x - radius): x + radius + 1]) for x in range(w)] for y in range(h)]
    return [[any(rows[yy][x] for yy in range(max(0, y - radius), min(h, y + radius + 1))) for x in range(w)]
            for y in range(h)]  # fmt: skip


def propose(path: Path) -> dict | None:
    """Best single-part box as normalised (x1, y1, x2, y2) with a score in [0, 1], or None when nothing plausible."""
    from PIL import Image, ImageFilter  # noqa: PLC0415

    with Image.open(path) as image:
        gray = image.convert("L")
        scale = WORK_SIDE / max(gray.size)
        size = (max(8, round(gray.width * scale)), max(8, round(gray.height * scale)))
        small = gray.resize(size, Image.Resampling.BOX)
    w, h = small.size
    blurred = small.filter(ImageFilter.BoxBlur(max(4, round(max(w, h) * 0.12))))
    a, b = small.tobytes(), blurred.tobytes()
    diff = [abs(a[i] - b[i]) for i in range(w * h)]
    threshold = max(otsu(diff), 14)
    mask = [[diff[y * w + x] > threshold for x in range(w)] for y in range(h)]
    for cells in regions(mask):  # a region that touches the border is a paper edge or a rotation corner: erase it first
        if any(y in (0, h - 1) or x in (0, w - 1) for y, x in cells):
            for y, x in cells:
                mask[y][x] = False
    best = None
    for cells in regions(dilate(mask, 2)):
        raw = [(y, x) for y, x in cells if mask[y][x]]
        if not raw:
            continue
        area = len(raw) / (w * h)
        if not MIN_AREA <= area <= MAX_AREA:
            continue
        ry, rx = [c[0] for c in raw], [c[1] for c in raw]
        centre = ((min(rx) + max(rx)) / 2 / w - 0.5, (min(ry) + max(ry)) / 2 / h - 0.5)
        score = area ** 0.5 * (1 - min(1.0, (centre[0] ** 2 + centre[1] ** 2) ** 0.5 * 1.4))
        if best is None or score > best[0]:
            best = (score, min(rx), min(ry), max(rx) + 1, max(ry) + 1)
    if best is None:
        return None
    score, x1, y1, x2, y2 = best
    x1, y1, x2, y2 = refine(a, w, h, (x1, y1, x2, y2))
    mx, my = MARGIN * (x2 - x1), MARGIN * (y2 - y1)
    return {"box": (max(0.0, (x1 - mx) / w), max(0.0, (y1 - my) / h), min(1.0, (x2 + mx) / w), min(1.0, (y2 + my) / h)),
            "score": round(score, 3)}  # fmt: skip


def refine(gray: bytes, w: int, h: int, box: tuple) -> tuple:
    """Tighten a box: compare the pixels of a window around it with the median of the ring outside the box."""
    x1, y1, x2, y2 = box
    pad = max(3, round(0.3 * max(x2 - x1, y2 - y1)))
    wx1, wy1, wx2, wy2 = max(0, x1 - pad), max(0, y1 - pad), min(w, x2 + pad), min(h, y2 + pad)
    inner = max(1, round(0.1 * max(x2 - x1, y2 - y1)))
    ring = [gray[y * w + x] for y in range(wy1, wy2) for x in range(wx1, wx2)
            if not (x1 - inner <= x < x2 + inner and y1 - inner <= y < y2 + inner)]  # fmt: skip
    if len(ring) < 20:
        return box
    background = sorted(ring)[len(ring) // 2]
    window = [[abs(gray[y * w + x] - background) for x in range(wx1, wx2)] for y in range(wy1, wy2)]
    cut = max(14, otsu([v for row in window for v in row]))
    mask = [[v > cut for v in row] for row in window]
    best = None
    for cells in regions(dilate(mask, 1)):
        raw = [(y, x) for y, x in cells if mask[y][x]]
        if not raw or any(y in (0, len(mask) - 1) or x in (0, len(mask[0]) - 1) for y, x in raw):
            continue
        if best is None or len(raw) > best[0]:
            ys, xs = [c[0] for c in raw], [c[1] for c in raw]
            best = (len(raw), wx1 + min(xs), wy1 + min(ys), wx1 + max(xs) + 1, wy1 + max(ys) + 1)
    if best is None or (best[3] - best[1]) * (best[4] - best[2]) < 0.25 * (x2 - x1) * (y2 - y1):
        return box
    return best[1:]


def iou(a: tuple, b: tuple) -> float:
    ix, iy = max(0.0, min(a[2], b[2]) - max(a[0], b[0])), max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def yolo_box(line: str) -> tuple:
    _, cx, cy, w, h = line.split()
    cx, cy, w, h = float(cx), float(cy), float(w), float(h)
    return (cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)


def evaluate(source: Path, n: int = 300, seed: int = 42, only_class: str | None = None) -> dict:
    classes = ["Bolt", "Nut", "Screw", "Washer"]
    candidates = []
    for label in sorted((source / "labels").glob("*.txt")):
        lines = [ln for ln in label.read_text(encoding="utf-8").splitlines() if ln.strip()]
        image = next((p for p in (source / "images").glob(label.stem + ".*")), None)
        if len(lines) == 1 and image and (only_class is None or classes[int(lines[0].split()[0])] == only_class):
            candidates.append((image, classes[int(lines[0].split()[0])], yolo_box(lines[0])))
    random.Random(seed).shuffle(candidates)
    results = []
    for image, klass, truth in candidates[:n]:
        found = propose(image)
        results.append({"image": image.name, "class": klass, "iou": iou(found["box"], truth) if found else 0.0,
                        "proposed": found is not None})  # fmt: skip
    values = [r["iou"] for r in results]

    def share(t):
        return round(sum(v >= t for v in values) / len(values), 3) if values else None

    per_class = {k: round(statistics.median([r["iou"] for r in results if r["class"] == k]), 3)
                 for k in classes if any(r["class"] == k for r in results)}  # fmt: skip
    median = round(statistics.median(values), 3) if values else None
    return {
        "images": len(results), "proposed": sum(r["proposed"] for r in results), "median_iou": median,
        "iou_ge_0.5": share(0.5), "iou_ge_0.75": share(0.75), "iou_ge_0.9": share(0.9),
        "median_iou_per_class": per_class, "worst": sorted(results, key=lambda r: r["iou"])[:5],
    }  # fmt: skip


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("evaluate")
    one.add_argument("--source", type=Path, required=True)
    one.add_argument("--n", type=int, default=300)
    one.add_argument("--seed", type=int, default=42)
    one.add_argument("--only-class")
    two = commands.add_parser("propose")
    two.add_argument("--images", type=Path, required=True)
    two.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.command == "evaluate":
            print(json.dumps(evaluate(args.source, args.n, args.seed, args.only_class), indent=1))
            return 0
        rows = []
        for image in sorted(p for p in args.images.iterdir() if p.suffix.lower() in {".png", ".jpg", ".jpeg"}):
            found = propose(image)
            rows.append({"image": image.name, "x1": "", "y1": "", "x2": "", "y2": "", "score": ""} if not found else
                        {"image": image.name, **dict(zip(("x1", "y1", "x2", "y2"), (f"{v:.5f}" for v in found["box"]),
                                                          strict=True)), "score": found["score"]})  # fmt: skip
        with args.out.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=["image", "x1", "y1", "x2", "y2", "score"])
            writer.writeheader()
            writer.writerows(rows)
        print(f"{sum(1 for r in rows if r['x1'])} proposals for {len(rows)} images")
    except (OSError, ValueError) as error:
        print(f"refused: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
