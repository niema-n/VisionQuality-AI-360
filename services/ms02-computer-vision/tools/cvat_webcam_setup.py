"""Create (idempotently) the CVAT project and annotation guide for the independent webcam capture set.

The project holds only the four target classes and reviewer attributes; capture provenance (part, burst, session,
camera settings, consent) lives in the capture manifest, not in CVAT, because CVAT's YOLO export drops it.
With --images and --task, also create one task from a folder of already validated images (no annotations).
Reuses the stdlib CVAT client of cvat_review_import.py. The password is read from a file and never printed.
"""

from __future__ import annotations

import argparse
import importlib.util
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("cvat_review_import", HERE / "cvat_review_import.py")
base = importlib.util.module_from_spec(spec)
sys.modules["cvat_review_import"] = base
spec.loader.exec_module(base)

wc_spec = importlib.util.spec_from_file_location("webcam_collection", HERE / "webcam_collection.py")
wc = importlib.util.module_from_spec(wc_spec)
sys.modules["webcam_collection"] = wc
wc_spec.loader.exec_module(wc)

PROJECT = "VisionQuality webcam - independent capture set"
PILOT_PROJECT = "VisionQuality webcam - PILOT (10 parts per class, never used for training or evaluation)"
ATTRIBUTES = [
    {"name": "part_id", "mutable": False, "input_type": "text", "default_value": "", "values": []},
    {"name": "material", "mutable": False, "input_type": "select", "default_value": "unknown",
     "values": ["unknown", "steel", "zinc", "black-oxide", "brass", "stainless", "plastic"]},
    {"name": "size", "mutable": False, "input_type": "text", "default_value": "", "values": []},
    {"name": "review", "mutable": True, "input_type": "select", "default_value": "drawn",
     "values": ["drawn", "reviewed_1", "reviewed_2", "disputed"]},
]  # fmt: skip
GUIDE = """# Webcam capture set - annotation guide

Independent real-image set: it evaluates detectors and is never used for training or threshold tuning.

## Classes (thread length alone never decides)
Decide in this order and stop at the first clear answer:
1. Recess drive (slot, Phillips, Torx, hexagon socket) on a countersunk, pan, button or cheese head: **Screw**.
2. Sharp point, wood or self-tapping thread: **Screw**.
3. @@RULE3@@
4. A nut or washer in the same photograph proves nothing without another cue.
5. **Nut**: internally threaded. **Washer**: flat or spring ring, boxed on its own even when seated on a bolt.
6. Two cues in conflict: set `review` to `disputed`; do not guess.

## Boxes
1. One tight axis-aligned rectangle per visible fastener, edges on the outermost visible pixels of the part.
2. Partly hidden parts: box the visible extent and tick *occluded*. Skip parts visible for less than about 20 %.
3. Stacked or touching parts get separate boxes. Do not box a washer already seated on a nut as part of the nut.
4. Empty control images stay empty and are never labelled to "fix" a miss.
5. Never draw on the scale target or on non-fastener objects.

## Attributes
`part_id` is the physical part ID written on the capture sheet; `material` and `size` as read from the part;
`review` moves drawn, then reviewed_1 (first checker), then reviewed_2 (second checker). Disagreements are resolved
by a third person before release; the signed decision is recorded outside CVAT.

## Do not
Use images from other projects here. Share a physical part, burst or session between this set and any training set.
"""


SIMULATION_PROJECT = ("SIMULATION technical pilot - authorised local images, NOT webcam, never training or "
                      "evaluation")  # fmt: skip
SIMULATION_NOTE = """> **SIMULATION.** Every image here is a copy of an authorised local dataset image, played as a
> stand-in for a webcam capture. It is not a physical capture and never enters the independent webcam
> set, a training bundle or an evaluation. Its boxes are machine proposals (source `auto`) to be
> corrected, to rehearse the review.

"""


def proposal_xml(items: list[dict]) -> str:
    """CVAT 1.1 annotations for machine proposals: rectangles of source `auto`, the class from the part sheet."""
    from xml.sax.saxutils import quoteattr  # noqa: PLC0415

    out = ['<?xml version="1.0" encoding="utf-8"?>', "<annotations><version>1.1</version>"]
    for index, item in enumerate(items):
        out.append(f'<image id="{index}" name={quoteattr(item["image"])} width="{item["width"]}" '
                   f'height="{item["height"]}">')  # fmt: skip
        if item.get("box"):
            x1, y1, x2, y2 = item["box"]
            w, h = item["width"], item["height"]
            out.append(f'<box label={quoteattr(item["class"])} source="auto" occluded="0" xtl="{x1 * w:.2f}" '
                       f'ytl="{y1 * h:.2f}" xbr="{x2 * w:.2f}" ybr="{y2 * h:.2f}" z_order="0">'
                       f'<attribute name="part_id">{item["part_id"]}</attribute>'
                       '<attribute name="material">unknown</attribute><attribute name="size"></attribute>'
                       '<attribute name="review">drawn</attribute></box>')  # fmt: skip
        out.append("</image>")
    return "\n".join(out + ["</annotations>"])


def read_proposals(path: Path) -> dict[str, tuple]:
    """autobox.py proposals.csv -> {image: (x1, y1, x2, y2) normalised}; images without a proposal are absent."""
    import csv  # noqa: PLC0415

    with path.open(encoding="utf-8-sig", newline="") as handle:
        rows = [r for r in csv.DictReader(handle) if r["x1"]]
    return {r["image"]: tuple(float(r[k]) for k in ("x1", "y1", "x2", "y2")) for r in rows}


def preload(cvat, task: int, items: list[dict]) -> int:
    import io  # noqa: PLC0415
    import urllib.parse  # noqa: PLC0415
    import zipfile  # noqa: PLC0415

    payload = io.BytesIO()
    with zipfile.ZipFile(payload, "w") as archive:
        archive.writestr("annotations.xml", proposal_xml(items))
    reply = cvat.call("POST", f"/api/tasks/{task}/annotations?format={urllib.parse.quote('CVAT 1.1')}",
                      multipart=[("annotation_file", payload.getvalue(), "proposals.zip")])  # fmt: skip
    if "rq_id" in reply:
        cvat.wait(reply["rq_id"], "proposal import")
    return sum(1 for item in items if item.get("box"))


def box_iou(a: tuple, b: tuple) -> float:
    ix, iy = max(0.0, min(a[2], b[2]) - max(a[0], b[0])), max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def compare_proposals(proposals: dict[str, tuple], final: dict[str, list[tuple]]) -> dict:
    """How much the reviewers changed the machine proposals (all boxes normalised x1, y1, x2, y2).

    unchanged: IoU >= 0.95 with a final box; adjusted: 0.75 to 0.95; redrawn: 0.5 to 0.75; rejected: below 0.5 or no
    final box left; added: final boxes that no proposal matched (multi-part scenes, misses). Measured, not assumed."""
    counts = {"unchanged": 0, "adjusted": 0, "redrawn": 0, "rejected": 0}
    ious, matched = [], {}
    for image, box in proposals.items():
        finals = final.get(image, [])
        best = max(((box_iou(box, f), i) for i, f in enumerate(finals)), default=(0.0, -1))
        ious.append(best[0])
        counts["unchanged" if best[0] >= 0.95 else "adjusted" if best[0] >= 0.75 else "redrawn" if best[0] >= 0.5
               else "rejected"] += 1  # fmt: skip
        if best[0] >= 0.5:
            matched.setdefault(image, set()).add(best[1])
    added = sum(len(boxes) - len(matched.get(image, ())) for image, boxes in final.items() if image in proposals) + sum(
        len(boxes) for image, boxes in final.items() if image not in proposals)  # fmt: skip
    total = len(proposals) or 1
    median = round(sorted(ious)[len(ious) // 2], 3) if ious else None
    accepted = round((counts["unchanged"] + counts["adjusted"]) / total, 3)
    return {**counts, "added": added, "proposals": len(proposals), "accepted_share": accepted, "median_iou": median}


def fetch_final(cvat, task: int) -> dict[str, list[tuple]]:
    """The task's current rectangles as {image: [normalised box]}."""
    frames = cvat.call("GET", f"/api/tasks/{task}/data/meta")["frames"]
    result: dict[str, list[tuple]] = {f["name"]: [] for f in frames}
    for shape in cvat.call("GET", f"/api/tasks/{task}/annotations")["shapes"]:
        frame = frames[shape["frame"]]
        x1, y1, x2, y2 = shape["points"][:4]
        w, h = frame["width"], frame["height"]
        result[frame["name"]].append((x1 / w, y1 / h, x2 / w, y2 / h))
    return result


def adopted_rule_3() -> str:
    """Rule 3 of the adopted taxonomy version (taxonomy_rules.json), the single source of the wording."""
    import json  # noqa: PLC0415

    rules = json.loads((HERE / "taxonomy_rules.json").read_text(encoding="utf-8"))
    return rules["versions"][rules["adopted"]]["rule_3"]


GUIDE = GUIDE.replace("@@RULE3@@", adopted_rule_3())


def gate(manifest: Path, images: Path) -> list[Path]:
    """Images allowed into a CVAT task: only those of a manifest that validates, in manifest order."""
    rows = wc.read_manifest(manifest)
    report = wc.validate(rows, images)
    if not report["ok"]:
        raise SystemExit("refused, the manifest does not validate:\n  " + "\n  ".join(report["problems"][:20]))
    return [images / row["image"] for row in rows]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--cvat", default="http://localhost:8088")
    parser.add_argument("--username", default="vq-reviewer")
    parser.add_argument("--password-file", type=Path, required=True)
    parser.add_argument("--images", type=Path, help="folder of validated images for one task")
    parser.add_argument("--task", help="task name, e.g. WC-2026-12-22-S1-LOT1")
    parser.add_argument("--manifest", type=Path, help="capture manifest; required with --images, must validate")
    parser.add_argument("--pilot", action="store_true", help="use the separate pilot project, not the final set")
    parser.add_argument("--simulation", type=Path, metavar="PACK_DIR",
                        help="import a simulation pack (simulation_pack.json) into the separate SIMULATION project")
    parser.add_argument("--proposals", type=Path, help="autobox.py proposals.csv: preload boxes of source `auto`")
    parser.add_argument("--sync-guide", action="store_true",
                        help="rewrite the guide of the selected project with the current text (after a rule change)")
    parser.add_argument("--compare-task", type=int, metavar="ID",
                        help="after review: compare the task's boxes with --proposals and print how much was changed")
    args = parser.parse_args()
    project_name = SIMULATION_PROJECT if args.simulation else PILOT_PROJECT if args.pilot else PROJECT
    cvat = base.Cvat(args.cvat, args.username, args.password_file.read_text(encoding="ascii").strip())
    if args.compare_task:
        if not args.proposals:
            raise SystemExit("refused: --compare-task needs --proposals")
        import json  # noqa: PLC0415

        report = compare_proposals(read_proposals(args.proposals), fetch_final(cvat, args.compare_task))
        print(json.dumps(report, indent=1))
        return
    existing = [p for p in cvat.call("GET", "/api/projects?page_size=100")["results"] if p["name"] == project_name]
    if existing:
        project = existing[0]["id"]
        print("project exists", project)
    else:
        project = cvat.call(
            "POST",
            "/api/projects",
            {"name": project_name, "labels": [{"name": name, "attributes": ATTRIBUTES} for name in base.LABELS]},
        )["id"]
        print("project created", project)
    if args.sync_guide:
        guide_id = cvat.call("GET", f"/api/projects/{project}").get("guide_id")
        note = SIMULATION_NOTE if args.simulation else ""
        if guide_id is None:
            raise SystemExit("refused: the project has no guide to rewrite")
        cvat.call("PATCH", f"/api/guides/{guide_id}", {"markdown": note + GUIDE})
        print("guide rewritten for project", project)
        return
    if cvat.call("GET", f"/api/projects/{project}").get("guide_id") is None:
        note = SIMULATION_NOTE if args.simulation else ""
        cvat.call("POST", "/api/guides", {"project_id": project, "markdown": note + GUIDE})
        print("guide created")
    if args.simulation:
        import json  # noqa: PLC0415

        pack = json.loads((args.simulation / "simulation_pack.json").read_text(encoding="utf-8"))
        if pack.get("simulation") is not True:
            raise SystemExit("refused: the pack does not declare simulation: true")
        proposals = read_proposals(args.proposals) if args.proposals else {}
        items = [{"image": i["file"], "class": i["expected_class"], "part_id": i["file"].rsplit(".", 1)[0],
                  "width": i["width"], "height": i["height"], "box": proposals.get(i["file"])} for i in pack["images"]]
        task = base.create_task(cvat, project, args.task or "SIMULATION pack (40 images)",
                                [args.simulation / i["file"] for i in pack["images"]])
        print("task", task, len(items), "images,", preload(cvat, task, items), "proposals preloaded")
    elif args.images and args.task:
        if not args.manifest:
            raise SystemExit("refused: --images needs --manifest so that only validated captures enter CVAT")
        images = gate(args.manifest, args.images)
        task = base.create_task(cvat, project, args.task, images)
        print("task", task, len(images), "images")
        if args.proposals:
            rows = wc.read_manifest(args.manifest)
            proposals = read_proposals(args.proposals)
            items = []
            for row in rows:
                classes = [c for c in row["classes_present"].split(";") if c]
                single = row["scene_type"] == "single" and len(classes) == 1
                width, height = (int(v) for v in row["resolution"].lower().split("x"))
                items.append({"image": row["image"], "class": classes[0] if single else "", "part_id": row["part_id"],
                              "width": width, "height": height, "box": proposals.get(row["image"]) if single else None})
            print(preload(cvat, task, items), "single-part proposals preloaded; other scenes are left to the reviewer")


if __name__ == "__main__":
    main()
