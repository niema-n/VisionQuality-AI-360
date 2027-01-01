"""Create grouped review tasks (and an optional proposal pilot task) in a separate CVAT project.

Existing CVAT projects and tasks are never modified. Machine proposals carry `source="auto"` and a `confidence`
attribute and are not validated annotations. Standard library only; the CVAT password is read from a file.

Tasks created in the new project "ARG_FIXINGS_3_v4 - grouped review + auto-proposal pilot (NOT VALIDATED)":
  * PILOT proposals: the images of a proposal JSON with their filtered Grounding DINO boxes;
  * EMPTY 62 grouped by scene lane: the 62 empty-label images, no boxes, ordered by lane then name;
  * NEAR DUPLICATES ordered by candidate group: the 23 candidate-pair images with a copy of the derived boxes.
Also writes `triage.csv` (lane, near-duplicate group, pilot result) next to --workdir.
"""

from __future__ import annotations

import argparse
import csv
import importlib.util
import io
import json
import re
import urllib.parse
import zipfile
from pathlib import Path
from xml.sax.saxutils import quoteattr

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("cvat_review_import", HERE / "cvat_review_import.py")
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)

LABELS = base.LABELS
LANES = {
    "env": "A robot-board frames (hypothesis: mostly background, unverified)",
    "PXL": "B workshop phone photos (hypothesis: small hardware possible, unverified)",
}


def lane(image: str) -> str:
    stem = image.split("/")[-1].split(".rf.")[0]
    family = re.sub(r"[\d_-]+(jpe?g)?.*$", "", stem).rstrip("_-") or "num"
    return LANES.get(family, "C other scenes (unverified)")


def cvat_xml(rows: list[dict]) -> str:
    """CVAT for images 1.1: rows are {name, width, height, boxes: [(label, x1, y1, x2, y2, confidence|None)]}."""
    out = ['<?xml version="1.0" encoding="utf-8"?>', "<annotations><version>1.1</version>"]
    for index, row in enumerate(rows):
        out.append(
            f'<image id="{index}" name={quoteattr(row["name"])} width="{row["width"]}" height="{row["height"]}">'
        )
        for label, x1, y1, x2, y2, confidence in row["boxes"]:
            source = "auto" if confidence is not None else "manual"
            out.append(
                f'<box label="{label}" source="{source}" occluded="0" xtl="{x1:.2f}" ytl="{y1:.2f}" '
                f'xbr="{x2:.2f}" ybr="{y2:.2f}" z_order="0">'
            )
            if confidence is not None:
                out.append(f'<attribute name="confidence">{confidence:.3f}</attribute>')
            out.append("</box>")
        out.append("</image>")
    return "\n".join(out + ["</annotations>"])


def import_xml(cvat, task: int, rows: list[dict], workdir: Path, tag: str) -> None:
    payload = io.BytesIO()
    with zipfile.ZipFile(payload, "w") as archive:
        archive.writestr("annotations.xml", cvat_xml(rows))
    reply = cvat.call(
        "POST",
        f"/api/tasks/{task}/annotations?format={urllib.parse.quote('CVAT 1.1')}",
        multipart=[("annotation_file", payload.getvalue(), f"{tag}.zip")],
    )
    if "rq_id" in reply:
        cvat.wait(reply["rq_id"], f"annotation import {tag}")


def jpeg_size(path: Path) -> tuple[int, int]:
    """Read (width, height) from the first JPEG start-of-frame marker; no imaging library needed."""
    data = path.read_bytes()
    position = 2
    while position + 9 < len(data):
        if data[position] != 0xFF:
            position += 1
            continue
        marker = data[position + 1]
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            return int.from_bytes(data[position + 7 : position + 9], "big"), int.from_bytes(
                data[position + 5 : position + 7], "big"
            )
        position += 2 + int.from_bytes(data[position + 2 : position + 4], "big")
    raise ValueError(f"no JPEG frame header in {path}")


def read_gt(label: Path, width: int, height: int) -> list[tuple]:
    rows = []
    for line in label.read_text().splitlines():
        parts = line.split()
        if len(parts) == 5:
            c, cx, cy, w, h = int(parts[0]), *(float(v) for v in parts[1:])
            rows.append(
                (
                    LABELS[c],
                    (cx - w / 2) * width,
                    (cy - h / 2) * height,
                    (cx + w / 2) * width,
                    (cy + h / 2) * height,
                    None,
                )
            )
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cvat", default="http://localhost:8088")
    parser.add_argument("--username", default="vq-reviewer")
    parser.add_argument("--password-file", type=Path, required=True)
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--review", type=Path, required=True)
    parser.add_argument("--proposals", type=Path, required=True, help="JSON from autolabel_groundingdino.py")
    parser.add_argument("--min-score", type=float, default=0.25)
    parser.add_argument("--max-area", type=float, default=0.10)
    parser.add_argument("--workdir", type=Path, required=True)
    args = parser.parse_args()
    args.workdir.mkdir(parents=True, exist_ok=True)

    def table(name):
        return list(csv.DictReader((args.review / name).open(encoding="utf-8-sig")))

    empty = sorted({row["image"] for row in table("empty-label-review.csv")})
    groups = {row["image"]: row["group_id"] for row in table("group-split-proposal/group-split-candidate.csv")}
    multi = {g for g in groups.values() if not g.startswith("single-")}
    near = sorted((image for image, g in groups.items() if g in multi), key=lambda image: (groups[image], image))
    pilot = json.loads(args.proposals.read_text())["records"]
    pilot_by_image = {r["image"]: r for r in pilot}

    ordered_empty = sorted(empty, key=lambda image: (lane(image), image))
    with (args.workdir / "triage.csv").open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            [
                "image",
                "split",
                "scene_lane",
                "near_duplicate_group",
                "pilot_proposals_ge_min_score",
                "reviewer_verdict",
                "notes",
            ]
        )
        for image in ordered_empty:
            record = pilot_by_image.get(image)
            kept = "" if record is None else sum(p["score"] >= args.min_score for p in record["proposals"])
            writer.writerow(
                [
                    image,
                    image.split("/")[0],
                    lane(image),
                    groups.get(image, "") if groups.get(image, "") in multi else "",
                    kept,
                    "",
                    "",
                ]
            )

    cvat = base.Cvat(args.cvat, args.username, args.password_file.read_text(encoding="ascii").strip())
    attribute = {"name": "confidence", "mutable": False, "input_type": "text", "default_value": "", "values": []}
    project = cvat.call(
        "POST",
        "/api/projects",
        {
            "name": "ARG_FIXINGS_3_v4 - grouped review + auto-proposal pilot (NOT VALIDATED)",
            "labels": [{"name": name, "attributes": [attribute]} for name in LABELS],
        },
    )["id"]
    print("project", project)

    # 1. Pilot proposals (score and area filtered); images without a kept proposal stay in the task, empty.
    images = [args.dataset / r["image"] for r in pilot]
    task = base.create_task(
        cvat, project, "PILOT 10 Grounding DINO tiny proposals (gate FAILED - NOT VALIDATED)", images
    )
    rows = []
    for r in pilot:
        boxes = [
            (p["class"], *p["xyxy_px"], p["score"])
            for p in r["proposals"]
            if p["score"] >= args.min_score
            and (p["xyxy_px"][2] - p["xyxy_px"][0]) * (p["xyxy_px"][3] - p["xyxy_px"][1])
            <= args.max_area * r["width"] * r["height"]
        ]
        rows.append({"name": Path(r["image"]).name, "width": r["width"], "height": r["height"], "boxes": boxes})
    import_xml(cvat, task, rows, args.workdir, "pilot")
    print("task", task, "pilot", len(rows), "images", sum(len(r["boxes"]) for r in rows), "proposals")

    # 2. Empty-label images grouped by scene lane, no boxes.
    task = base.create_task(
        cvat,
        project,
        "EMPTY 62 grouped by scene lane (no boxes, review order A-B-C)",
        [args.dataset / image for image in ordered_empty],
    )
    print("task", task, "empty grouped", len(ordered_empty))

    # 3. Near-duplicate candidates ordered by group, with a copy of the derived boxes for side-by-side checking.
    task = base.create_task(
        cvat,
        project,
        "NEAR DUPLICATES ordered by candidate group (copy of derived boxes)",
        [args.dataset / image for image in near],
    )
    rows = []
    for image in near:
        path = args.dataset / image
        width, height = jpeg_size(path)
        label = path.parent.parent / "labels" / (path.stem + ".txt")
        rows.append({"name": path.name, "width": width, "height": height, "boxes": read_gt(label, width, height)})
    import_xml(cvat, task, rows, args.workdir, "near")
    print("task", task, "near duplicates", len(near), "images", sum(len(r["boxes"]) for r in rows), "boxes")
    print("groups:", {g: [i for i in near if groups[i] == g].__len__() for g in sorted({groups[i] for i in near})})


if __name__ == "__main__":
    main()
