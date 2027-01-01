"""Import the downloaded external datasets into local CVAT projects for review, with their ORIGINAL class names.

  mvtec   MVTec Screws v1.1 (CC BY-NC-SA 4.0, research only): oriented boxes become CVAT rotated rectangles
  yolo    a YOLO dataset (Mendeley bolts, Roboflow exports): imported with the Ultralytics YOLO Detection format
  tasks   any source of external_sources.json (YOLO or Roboflow COCO) as CVAT tasks of N images with the original class
          names: polygon rows become their enclosing box, and nothing is mapped. Small tasks avoid the timeouts that
          one huge upload causes.
Nothing is mapped to the project taxonomy here and nothing leaves the machine. Each project name carries the licence.
Reuses the stdlib CVAT client of cvat_review_import.py. The CVAT password is read from a file, never printed.

MVTec box convention (README v1.1): (row, col, width, height, phi): width along the orientation, phi in radians,
counter-clockwise on screen from the column axis. CVAT stores an unrotated rectangle plus a clockwise rotation in
degrees about its centre, so rotation = -degrees(phi) modulo 360.
"""

from __future__ import annotations

import argparse
import importlib.util
import io
import json
import math
import os
import sys
import urllib.parse
import zipfile
from pathlib import Path
from xml.sax.saxutils import quoteattr

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("cvat_review_import", HERE / "cvat_review_import.py")
base = importlib.util.module_from_spec(spec)
sys.modules["cvat_review_import"] = base
spec.loader.exec_module(base)

MVTEC_PROJECT = "MVTec Screws v1.1 - CC BY-NC-SA 4.0 research only (original types)"


def mvtec_rows(root: Path, limit: int | None = None) -> tuple[list[str], list[dict]]:
    data = json.loads((root / "mvtec_screws.json").read_text(encoding="utf-8"))
    names = {c["id"]: c["name"] for c in data["categories"]}
    grouped: dict[int, list] = {}
    for a in data["annotations"]:
        grouped.setdefault(a["image_id"], []).append(a)
    rows = []
    for image in sorted(data["images"], key=lambda i: i["file_name"])[:limit]:
        boxes = []
        for a in grouped.get(image["id"], []):
            row, col, w, h, phi = a["bbox"]
            boxes.append((names[a["category_id"]], col - w / 2, row - h / 2, col + w / 2, row + h / 2,
                          (-math.degrees(phi)) % 360))  # fmt: skip
        rows.append({"name": image["file_name"], "width": image["width"], "height": image["height"], "boxes": boxes})
    return sorted(names.values()), rows


def corners(x1: float, y1: float, x2: float, y2: float, rotation: float) -> list[tuple[float, float]]:
    """Screen corners of a CVAT rotated rectangle (clockwise degrees about its centre, y axis down)."""
    cx, cy, t = (x1 + x2) / 2, (y1 + y2) / 2, math.radians(rotation)
    return [(cx + dx * math.cos(t) - dy * math.sin(t), cy + dx * math.sin(t) + dy * math.cos(t))
            for dx, dy in ((x1 - cx, y1 - cy), (x2 - cx, y1 - cy), (x2 - cx, y2 - cy), (x1 - cx, y2 - cy))]  # fmt: skip


def cvat_xml(rows: list[dict]) -> str:
    out = ['<?xml version="1.0" encoding="utf-8"?>', "<annotations><version>1.1</version>"]
    for index, row in enumerate(rows):
        out.append(
            f'<image id="{index}" name={quoteattr(row["name"])} width="{row["width"]}" height="{row["height"]}">'
        )
        for label, x1, y1, x2, y2, rotation in row["boxes"]:
            out.append(f'<box label={quoteattr(label)} source="file" occluded="0" xtl="{x1:.2f}" ytl="{y1:.2f}" '
                       f'xbr="{x2:.2f}" ybr="{y2:.2f}" rotation="{rotation:.2f}" z_order="0"></box>')  # fmt: skip
        out.append("</image>")
    return "\n".join(out + ["</annotations>"])


def yolo_archive(root: Path, target: Path) -> list[str]:
    """Zip a YOLO dataset with a data.yaml whose paths are archive-relative (CVAT rejects `../`). Returns the names."""
    sys.path.insert(0, str(HERE))
    import merge_sources  # noqa: PLC0415

    names = merge_sources.read_names(root)
    splits = [s for s in ("train", "valid", "val", "test") if (root / s / "images").is_dir()]
    if not splits:
        raise SystemExit("no <split>/images folder found")
    config = "".join(f"{'val' if s in ('valid', 'val') else s}: {s}/images\n" for s in splits) + f"\nnames: {names}\n"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_STORED) as archive:
        archive.writestr("data.yaml", config)
        for split in splits:
            for path in sorted((root / split).rglob("*")):
                if path.is_file():
                    archive.write(path, path.relative_to(root).as_posix())
    return names


def ready_dataset(source: dict, root: Path, out: Path) -> tuple[list[str], list[Path]]:
    """Hard-link the images and write box-only YOLO labels with the ORIGINAL class names (sorted, one id each)."""
    sys.path.insert(0, str(HERE))
    import merge_sources  # noqa: PLC0415

    items = list(merge_sources.items_for(source, root))
    names = sorted({b[0] for _image, _split, boxes, _poly in items for b in boxes}, key=str.lower)
    (out / "images").mkdir(parents=True, exist_ok=True)
    (out / "labels").mkdir(exist_ok=True)
    images = []
    for image, _split, boxes, _poly in items:
        if not image.is_file():
            print(f"skipped, listed in the annotations but not on disk: {image.name[:80]}", flush=True)
            continue
        target = out / "images" / image.name
        if not target.exists():
            try:
                os.link(image, target)
            except OSError:
                target.write_bytes(image.read_bytes())
        lines = [f"{names.index(n)} {cx:.6f} {cy:.6f} {w:.6f} {h:.6f}\n" for n, cx, cy, w, h in boxes]
        (out / "labels" / (image.stem + ".txt")).write_text("".join(lines), encoding="utf-8")
        images.append(target)
    return names, sorted(images)


def connect(args):
    return base.Cvat(args.cvat, args.username, args.password_file.read_text(encoding="ascii").strip())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--cvat", default="http://localhost:8088")
    parser.add_argument("--username", default="vq-reviewer")
    parser.add_argument("--password-file", type=Path, required=True)
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("mvtec")
    one.add_argument("--data", type=Path, required=True, help="the extracted v1.1 folder")
    one.add_argument("--limit", type=int, help="import only the first N images (sorted by name)")
    one.add_argument(
        "--task-size", type=int, default=48, help="images per CVAT task (local workers time out on huge tasks)"
    )
    two = commands.add_parser("yolo")
    two.add_argument("--data", type=Path, required=True)
    two.add_argument("--project-name", required=True, help="include the licence, e.g. 'Mendeley bolts (CC BY 4.0)'")
    two.add_argument("--workdir", type=Path, required=True)
    three = commands.add_parser("tasks")
    three.add_argument("source", help="id in external_sources.json")
    three.add_argument("--data", type=Path, required=True, help="dataset root (data.yaml or train/ folder)")
    three.add_argument("--project-name", required=True, help="include the licence and the GO/NO-GO decision")
    three.add_argument("--workdir", type=Path, required=True, help="new folder for the box-only copy of the dataset")
    three.add_argument("--task-size", type=int, default=100)
    args = parser.parse_args()
    cvat = connect(args)
    if args.command == "mvtec":
        labels, rows = mvtec_rows(args.data, args.limit)
        project = cvat.call("POST", "/api/projects", {"name": MVTEC_PROJECT, "labels": [{"name": n} for n in labels]})[
            "id"
        ]
        size, total = args.task_size, 0
        for start in range(0, len(rows), size):
            part = rows[start : start + size]
            name = f"MVTec Screws v1.1 images {start + 1}-{start + len(part)}"
            task = base.create_task(cvat, project, name, [args.data / "images" / r["name"] for r in part])
            payload = io.BytesIO()
            with zipfile.ZipFile(payload, "w") as archive:
                archive.writestr("annotations.xml", cvat_xml(part))
            reply = cvat.call("POST", f"/api/tasks/{task}/annotations?format={urllib.parse.quote('CVAT 1.1')}",
                              multipart=[("annotation_file", payload.getvalue(), "mvtec.zip")])  # fmt: skip
            if "rq_id" in reply:
                cvat.wait(reply["rq_id"], "annotation import")
            total += sum(len(r["boxes"]) for r in part)
            print("task", task, name, len(part), "images", flush=True)
        print("project", project, len(rows), "images", total, "boxes")
    elif args.command == "tasks":
        sys.path.insert(0, str(HERE))
        import merge_sources  # noqa: PLC0415

        if args.workdir.exists() and any(args.workdir.iterdir()):
            raise SystemExit(f"refused: {args.workdir} is not empty")
        names, images = ready_dataset(merge_sources.load_sources()[args.source], args.data, args.workdir)
        labels = [{"name": n} for n in names]
        project = cvat.call("POST", "/api/projects", {"name": args.project_name, "labels": labels})["id"]
        print("project", project, "classes", names, len(images), "images", flush=True)
        for start in range(0, len(images), args.task_size):
            part = images[start : start + args.task_size]
            name = f"{args.source} images {start + 1}-{start + len(part)}"
            task = base.create_task(cvat, project, name, part)
            base.import_labels(cvat, task, part, names, args.workdir, f"labels-{start}")
            print("task", task, name, len(part), "images", flush=True)
    else:
        args.workdir.mkdir(parents=True, exist_ok=True)
        archive = args.workdir / "yolo_for_cvat.zip"
        names = yolo_archive(args.data, archive)
        project = cvat.call(
            "POST", "/api/projects", {"name": args.project_name, "labels": [{"name": n} for n in names]}
        )["id"]
        reply = cvat.call("POST", f"/api/projects/{project}/dataset?format={urllib.parse.quote(base.FORMAT)}",
                          multipart=[("dataset_file", archive.read_bytes(), archive.name)])  # fmt: skip
        if "rq_id" in reply:
            cvat.wait(reply["rq_id"], "dataset import")
        print("project", project, "classes", names)


if __name__ == "__main__":
    main()
