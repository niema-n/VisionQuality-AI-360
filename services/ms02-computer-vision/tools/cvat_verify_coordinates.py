"""Verify, shape by shape, that a CVAT project holds the source annotations: label, coordinates and rotation.

Compares what CVAT stores (read through its API, read-only) with the MVTec Screws v1.1 annotation file:
  - same set of images, same number of shapes per image, every shape matched to exactly one source box
  - label equal, xtl/ytl/xbr/ybr equal within the 2-decimal precision of the import, rotation equal modulo 360
  - the four rotated corners computed from CVAT's (rectangle, rotation) equal the corners computed independently from
    the README convention (row, col, width, height, phi) within CORNER_TOLERANCE pixels
  - information only: how many corners fall outside the image (MVTec boxes may touch the border)
Exit code 0 only when nothing differs. The password is read from a file and never printed.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import math
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent


def load(name: str):
    spec = importlib.util.spec_from_file_location(name, HERE / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


imp = load("cvat_source_import")
harm = load("harmonize_mvtec")

PARAM_TOLERANCE = 0.011  # the import writes two decimals
CORNER_TOLERANCE = 0.05
Shape = tuple[str, float, float, float, float, float]  # label, xtl, ytl, xbr, ybr, rotation


def angle_gap(a: float, b: float) -> float:
    return abs((a - b + 180) % 360 - 180)


def source_boxes(root: Path) -> tuple[dict[str, list[Shape]], dict[str, dict]]:
    data = json.loads((root / "mvtec_screws.json").read_text(encoding="utf-8"))
    names = {c["id"]: c["name"] for c in data["categories"]}
    boxes: dict[str, list[Shape]] = defaultdict(list)
    sizes = {i["file_name"]: i for i in data["images"]}
    for image in data["images"]:
        boxes[image["file_name"]]
    ids = {i["id"]: i["file_name"] for i in data["images"]}
    for a in data["annotations"]:
        row, col, w, h, phi = a["bbox"]
        boxes[ids[a["image_id"]]].append((names[a["category_id"]], col - w / 2, row - h / 2, col + w / 2, row + h / 2,
                                          (-math.degrees(phi)) % 360))  # fmt: skip
    return boxes, sizes


def compare(expected: dict[str, list[Shape]], found: dict[str, list[Shape]], sizes: dict[str, dict]) -> dict:
    """Pair every found shape with an expected one; report each difference. Pure, so it can be tested."""
    problems, matched, outside = [], 0, 0
    for name in sorted(set(expected) | set(found)):
        if name not in found or name not in expected:
            problems.append(f"{name}: image present only in {'source' if name in expected else 'CVAT'}")
            continue
        pool = list(expected[name])
        if len(pool) != len(found[name]):
            problems.append(f"{name}: {len(found[name])} shapes in CVAT, {len(pool)} in the source")
        for shape in found[name]:
            best = None
            for index, ref in enumerate(pool):
                if ref[0] != shape[0]:
                    continue
                gap = max(*(abs(a - b) for a, b in zip(ref[1:5], shape[1:5], strict=True)), angle_gap(ref[5], shape[5]))
                if gap <= PARAM_TOLERANCE and (best is None or gap < best[0]):
                    best = (gap, index)
            if best is None:
                problems.append(f"{name}: no source box matches {shape[0]} {tuple(round(v, 2) for v in shape[1:])}")
                continue
            pool.pop(best[1])
            matched += 1
            image = sizes[name]
            outside += sum(not (0 <= x <= image["width"] and 0 <= y <= image["height"])
                           for x, y in imp.corners(*shape[1:]))  # fmt: skip
    return {"matched": matched, "problems": problems, "corners_outside_image": outside}


def convention_check(root: Path) -> dict:
    """Independent geometry: CVAT-style corners must equal README-convention corners for every source box."""
    data = json.loads((root / "mvtec_screws.json").read_text(encoding="utf-8"))
    worst, count = 0.0, 0
    for a in data["annotations"]:
        row, col, w, h, phi = a["bbox"]
        shape = (col - w / 2, row - h / 2, col + w / 2, row + h / 2, (-math.degrees(phi)) % 360)
        for (x1, y1), (x2, y2) in zip(imp.corners(*shape), harm.corners(row, col, w, h, phi), strict=True):
            worst = max(worst, math.hypot(x1 - x2, y1 - y2))
        count += 1
    return {"boxes": count, "worst_corner_gap_px": round(worst, 4), "ok": worst <= CORNER_TOLERANCE}


def fetch(cvat, project: int) -> dict[str, list[Shape]]:
    labels = {
        lab["id"]: lab["name"]
        for lab in cvat.call("GET", f"/api/labels?project_id={project}&page_size=200")["results"]
    }
    found: dict[str, list[Shape]] = defaultdict(list)
    tasks, page = [], 1
    while True:
        reply = cvat.call("GET", f"/api/tasks?project_id={project}&page_size=100&page={page}")
        tasks += reply["results"]
        if not reply.get("next"):
            break
        page += 1
    for task in tasks:
        frames = [f["name"] for f in cvat.call("GET", f"/api/tasks/{task['id']}/data/meta")["frames"]]
        for name in frames:
            found[name]
        for s in cvat.call("GET", f"/api/tasks/{task['id']}/annotations")["shapes"]:
            if s["type"] != "rectangle":
                raise RuntimeError(f"task {task['id']}: unexpected shape type {s['type']}")
            rotation = float(s.get("rotation", 0)) % 360
            found[frames[s["frame"]]].append((labels[s["label_id"]], *s["points"][:4], rotation))
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--cvat", default="http://localhost:8088")
    parser.add_argument("--username", default="vq-reviewer")
    parser.add_argument("--password-file", type=Path, required=True)
    parser.add_argument("--project", type=int, required=True)
    parser.add_argument("--data", type=Path, required=True, help="extracted MVTec v1.1 folder")
    args = parser.parse_args()
    expected, sizes = source_boxes(args.data)
    geometry = convention_check(args.data)
    cvat = imp.base.Cvat(args.cvat, args.username, args.password_file.read_text(encoding="ascii").strip())
    result = compare(expected, fetch(cvat, args.project), sizes)
    report = {
        "project": args.project,
        "source_images": len(expected),
        "source_boxes": sum(map(len, expected.values())),
        "matched_shapes": result["matched"],
        "corners_outside_image": result["corners_outside_image"],
        "convention": geometry,
        "differences": len(result["problems"]),
        "examples": result["problems"][:5],
    }
    print(json.dumps(report, indent=1))
    return 0 if not result["problems"] and geometry["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
