# ruff: noqa: E501
"""L15C.2C T2 - independent human review campaign built from the detector's validation errors (Bolt first).

`select` picks validation images (Bolt false negatives, Bolt false positives, plus controls with no error),
copies them under neutral names and preloads the ORIGINAL boxes only: the model's predictions are never shown
to the reviewer (they live in the manifest, used only when scoring). `cvat` creates one project and task.
Nothing here validates anything: verdicts must come from a person; the scorer refuses non-human provenance.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import importlib.util
import io
import json
import random
import shutil
import sys
import zipfile
from pathlib import Path
from xml.sax.saxutils import quoteattr

HERE = Path(__file__).resolve().parent
CLASSES = ["Bolt", "Nut", "Screw", "Washer"]
VERDICTS = ["undecided", "box_and_class_correct", "class_wrong", "box_wrong", "not_a_fastener", "unclear"]
PROJECT = "L15C.2C - Detector error review (independent human validation, blind to model output)"
GUIDE = """# Error review - what to do (about 2 minutes per image)

You see the ORIGINAL annotation of each image (box + class). You do not see the model's output.
For each box, set the attribute `verdict`:
- `box_and_class_correct`: the box surrounds one fastener and the class is right (rule v2 below).
- `class_wrong`: right object, wrong class (say which in `note`).
- `box_wrong`: the box is too big/small/shifted, or covers several parts.
- `not_a_fastener`: background, a tool, a shadow, a partial object too small to classify.
- `unclear`: you cannot decide from the image. Do not guess.
Do NOT move or delete boxes; if a fastener has no box, write `missing box` in the note of the nearest box.
Classes (rule v2, adopted for this academic exploration, not a universal mechanical definition):
**Bolt** = hexagonal or square head made for a wrench, even fully threaded; **Screw** = countersunk, pan, button or
cheese head, or a slot/Phillips/Torx drive, or a sharp/self-tapping point; **Nut** = internally threaded;
**Washer** = flat or spring ring. Two conflicting cues: choose `unclear`.
A human must decide. An AI proposal is not a validation and is rejected by the scorer.
"""  # noqa: E501


def sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def read_csv(p: Path) -> list[dict]:
    with p.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def select(analysis: Path, dataset: Path, out: Path, n_fn: int = 25, n_fp: int = 25, n_ctrl: int = 10, seed: int = 11) -> list[dict]:
    if out.exists() and any(out.iterdir()):
        raise FileExistsError(f"output folder is not empty: {out}")
    fn = [r for r in read_csv(analysis / "false_negatives.csv") if r["cls"] == "Bolt"]
    fp = [r for r in read_csv(analysis / "false_positives.csv") if r["pred"] == "Bolt"]
    fn_imgs = sorted({r["image"] for r in fn})
    fp_imgs = sorted({r["image"] for r in fp} - set(fn_imgs))
    rng = random.Random(seed)
    labels_dir = dataset / "valid" / "labels"
    bolt_ok = sorted(p.stem + ".jpg" for p in labels_dir.glob("*.txt") if any(ln.startswith("0 ") for ln in p.read_text().splitlines()))
    ctrl_pool = [i for i in bolt_ok if i not in set(fn_imgs) | set(fp_imgs)]
    picks = [(i, "false_negative") for i in rng.sample(fn_imgs, min(n_fn, len(fn_imgs)))]
    picks += [(i, "false_positive") for i in rng.sample(fp_imgs, min(n_fp, len(fp_imgs)))]
    picks += [(i, "control_no_error") for i in rng.sample(ctrl_pool, min(n_ctrl, len(ctrl_pool)))]
    rng.shuffle(picks)
    src = {Path(r["image"]).name: r["source"] for r in read_csv(dataset / "groups.csv")}
    (out / "images").mkdir(parents=True, exist_ok=True)
    manifest = []
    for number, (name, why) in enumerate(picks, 1):
        image = dataset / "valid" / "images" / name
        label = labels_dir / (Path(name).stem + ".txt")
        neutral = f"ER-{number:03d}{image.suffix.lower()}"
        shutil.copyfile(image, out / "images" / neutral)
        boxes = [ln.split() for ln in label.read_text().splitlines() if ln.strip()]
        manifest.append({"review_image": neutral, "source_image": name, "source": src.get(name, "?"), "why_selected": why,
                         "source_sha256": sha256(image), "label_sha256": sha256(label), "n_original_boxes": len(boxes),
                         "original_boxes_yolo": json.dumps(boxes)})  # fmt: skip
    write_manifest(out / "review_manifest.csv", manifest)
    return manifest


def write_manifest(path: Path, rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def annotation_xml(rows: list[dict], sizes: dict[str, tuple[int, int]]) -> str:
    out = ['<?xml version="1.0" encoding="utf-8"?>', "<annotations><version>1.1</version>"]
    for index, row in enumerate(rows):
        w, h = sizes[row["review_image"]]
        out.append(f'<image id="{index}" name={quoteattr(row["review_image"])} width="{w}" height="{h}">')
        for cls, cx, cy, bw, bh in json.loads(row["original_boxes_yolo"]):
            cx, cy, bw, bh = float(cx), float(cy), float(bw), float(bh)
            out.append(f'<box label="{CLASSES[int(cls)]}" source="file" occluded="0" xtl="{(cx - bw / 2) * w:.2f}" ytl="{(cy - bh / 2) * h:.2f}" '
                       f'xbr="{(cx + bw / 2) * w:.2f}" ybr="{(cy + bh / 2) * h:.2f}" z_order="0">'
                       '<attribute name="verdict">undecided</attribute><attribute name="note"></attribute></box>')  # fmt: skip
        out.append("</image>")
    return "\n".join(out + ["</annotations>"])


def create_in_cvat(out: Path, password_file: Path, url: str = "http://localhost:8088") -> dict:
    import urllib.parse

    spec = importlib.util.spec_from_file_location("cvat_review_import", HERE / "cvat_review_import.py")
    base = importlib.util.module_from_spec(spec)
    sys.modules["cvat_review_import"] = base
    spec.loader.exec_module(base)
    from PIL import Image

    cvat = base.Cvat(url, "vq-reviewer", password_file.read_text(encoding="ascii").strip())
    rows = read_csv(out / "review_manifest.csv")
    sizes = {r["review_image"]: Image.open(out / "images" / r["review_image"]).size for r in rows}
    attrs = [{"name": "verdict", "mutable": True, "input_type": "select", "default_value": "undecided", "values": VERDICTS},
             {"name": "note", "mutable": True, "input_type": "text", "default_value": "", "values": []}]  # fmt: skip
    project = cvat.call("POST", "/api/projects", {"name": PROJECT, "labels": [{"name": c, "attributes": attrs} for c in CLASSES]})["id"]
    cvat.call("POST", "/api/guides", {"project_id": project, "markdown": GUIDE})
    task = base.create_task(cvat, project, f"Detector error review, {len(rows)} images, original boxes only", [out / "images" / r["review_image"] for r in rows])
    payload = io.BytesIO()
    with zipfile.ZipFile(payload, "w") as z:
        z.writestr("annotations.xml", annotation_xml(rows, sizes))
    reply = cvat.call("POST", f"/api/tasks/{task}/annotations?format={urllib.parse.quote('CVAT 1.1')}", multipart=[("annotation_file", payload.getvalue(), "preload.zip")])
    if "rq_id" in reply:
        cvat.wait(reply["rq_id"], "preload")
    state = {"project": project, "task": task, "url": f"{url}/tasks/{task}"}
    (out / "cvat_state.json").write_text(json.dumps(state, indent=1), encoding="utf-8")
    return state


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("select")
    s.add_argument("--analysis", type=Path, default=Path("runs/l15c2/analysis"))
    s.add_argument("--dataset", type=Path, default=Path("runs/l15c2/train/dataset"))
    s.add_argument("--out", type=Path, required=True)
    c = sub.add_parser("cvat")
    c.add_argument("--out", type=Path, required=True)
    c.add_argument("--password-file", type=Path, required=True)
    a = ap.parse_args()
    if a.cmd == "select":
        m = select(a.analysis, a.dataset, a.out)
        print(json.dumps({"images": len(m), "by_reason": {k: sum(1 for r in m if r["why_selected"] == k) for k in {r["why_selected"] for r in m}}}))
    else:
        print(json.dumps(create_in_cvat(a.out, a.password_file)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
