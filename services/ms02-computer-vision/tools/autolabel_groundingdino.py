"""Zero-shot box proposals (Grounding DINO tiny) for the ARG_FIXINGS_3 v4 empty-label review queue.

Proposals are machine suggestions for a human reviewer. They are never annotations, never merged into labels
and never used for training. The model is loaded offline from a local Hugging Face cache.

Modes:
  --sample N      run on a deterministic, family-stratified sample of N images from the queue
  --all           run on every image of the queue
  --calibrate N   run on N already-labelled images and report agreement with the (unvalidated) derived boxes
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import time
from collections import defaultdict
from pathlib import Path

import torch
from PIL import Image
from torchvision.ops import batched_nms, box_iou
from transformers import AutoModelForZeroShotObjectDetection, AutoProcessor

CLASSES = ["Bolt", "Nut", "Screw", "Washer"]
PROMPT = "a bolt. a nut. a screw. a washer."
MODEL_ID = "IDEA-Research/grounding-dino-tiny"


def family(path: str) -> str:
    stem = path.split("/")[-1].split(".rf.")[0]
    return re.sub(r"[\d_-]+(jpe?g)?.*$", "", stem).rstrip("_-") or "num"


def stable_key(path: str) -> str:
    return hashlib.sha1(path.encode()).hexdigest()


def stratified_sample(paths: list[str], count: int) -> list[str]:
    """Round-robin over (family, split) strata, ordered by a stable hash, so the sample is reproducible."""
    strata: dict[tuple[str, str], list[str]] = defaultdict(list)
    for path in sorted(paths, key=stable_key):
        strata[family(path), path.split("/")[0]].append(path)
    order = sorted(strata, key=lambda key: (-len(strata[key]), key))
    chosen: list[str] = []
    while len(chosen) < count and any(strata.values()):
        for key in order:
            if strata[key] and len(chosen) < count:
                chosen.append(strata[key].pop(0))
    return chosen


def classify(phrase: str) -> tuple[int | None, str]:
    words = [index for index, name in enumerate(CLASSES) if name.lower() in phrase.lower()]
    if len(words) == 1:
        return words[0], "single"
    return (words[0], "multi_phrase") if words else (None, "no_class")


def propose(model, processor, image: Image.Image, threshold: float, max_area: float) -> list[dict]:
    inputs = processor(images=image, text=PROMPT, return_tensors="pt")
    with torch.no_grad():
        outputs = model(**inputs)
    result = processor.post_process_grounded_object_detection(
        outputs, inputs.input_ids, threshold=threshold, text_threshold=threshold, target_sizes=[image.size[::-1]]
    )[0]
    phrases = result.get("text_labels") or result["labels"]
    boxes, scores, kept = result["boxes"], result["scores"], []
    classes = []
    for index, phrase in enumerate(phrases):
        class_id, kind = classify(str(phrase))
        if class_id is not None:
            kept.append((index, class_id, kind, str(phrase)))
    if not kept:
        return []
    selected = torch.tensor([i for i, *_ in kept])
    classes = torch.tensor([c for _, c, _, _ in kept])
    survivors = batched_nms(boxes[selected], scores[selected], classes, 0.5)
    width, height = image.size
    out = []
    for position in survivors.tolist():
        index, class_id, kind, phrase = kept[position]
        x1, y1, x2, y2 = (float(v) for v in boxes[index])
        x1, y1, x2, y2 = max(0.0, x1), max(0.0, y1), min(float(width), x2), min(float(height), y2)
        if x2 - x1 < 2 or y2 - y1 < 2 or (x2 - x1) * (y2 - y1) > max_area * width * height:
            continue
        out.append(
            {
                "class_id": class_id,
                "class": CLASSES[class_id],
                "score": round(float(scores[index]), 4),
                "phrase": phrase,
                "phrase_kind": kind,
                "xyxy_px": [round(v, 1) for v in (x1, y1, x2, y2)],
            }
        )
    return sorted(out, key=lambda d: -d["score"])


def read_gt(label: Path, size: tuple[int, int]) -> list[tuple[int, list[float]]]:
    width, height = size
    rows = []
    for line in label.read_text().splitlines():
        parts = line.split()
        if len(parts) == 5:
            c, cx, cy, w, h = int(parts[0]), *(float(v) for v in parts[1:])
            rows.append((c, [(cx - w / 2) * width, (cy - h / 2) * height, (cx + w / 2) * width, (cy + h / 2) * height]))
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, required=True, help="fasteners-yolo candidate (derived boxes)")
    parser.add_argument("--review", type=Path, required=True, help="arg-fixings-v4-human-review directory")
    parser.add_argument("--model", required=True, help="local snapshot directory of grounding-dino-tiny")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--threshold", type=float, default=0.20)
    parser.add_argument(
        "--max-area", type=float, default=0.10, help="drop boxes covering more than this image fraction"
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--sample", type=int)
    group.add_argument("--all", action="store_true")
    group.add_argument("--calibrate", type=int)
    args = parser.parse_args()

    queue = [
        row["image"] for row in csv.DictReader((args.review / "empty-label-review.csv").open(encoding="utf-8-sig"))
    ]
    if args.calibrate:
        labelled = [
            str(p.relative_to(args.dataset)).replace("\\", "/")
            for p in sorted(args.dataset.glob("*/images/*.jpg"))
            if (p.parent.parent / "labels" / (p.stem + ".txt")).read_text().strip()
        ]
        images = stratified_sample(labelled, args.calibrate)
    else:
        images = stratified_sample(queue, args.sample) if args.sample else sorted(queue)

    torch.set_num_threads(4)
    processor = AutoProcessor.from_pretrained(args.model)
    model = AutoModelForZeroShotObjectDetection.from_pretrained(args.model).eval()
    records, started = [], time.time()
    for path in images:
        image = Image.open(args.dataset / path).convert("RGB")
        t = time.time()
        proposals = propose(model, processor, image, args.threshold, args.max_area)
        record = {
            "image": path,
            "width": image.width,
            "height": image.height,
            "seconds": round(time.time() - t, 2),
            "proposals": proposals,
        }
        if args.calibrate:
            gt = read_gt(args.dataset / (path.replace("/images/", "/labels/").rsplit(".", 1)[0] + ".txt"), image.size)
            hit = 0
            record["proposals_matching_gt"] = sum(
                any(
                    box_iou(torch.tensor([b]), torch.tensor([p["xyxy_px"]]))[0, 0].item() >= 0.5 and c == p["class_id"]
                    for c, b in gt
                )
                for p in proposals
            )
            for gt_class, gt_box in gt:
                best = max(
                    (
                        (box_iou(torch.tensor([gt_box]), torch.tensor([p["xyxy_px"]]))[0, 0].item(), p["class_id"])
                        for p in proposals
                    ),
                    default=(0.0, -1),
                )
                hit += best[0] >= 0.5 and best[1] == gt_class
            record["gt_boxes"], record["gt_matched_iou50_same_class"] = len(gt), hit
            iou = lambda a, b: box_iou(torch.tensor([a]), torch.tensor([b]))[0, 0].item()  # noqa: E731
            record["gt_matched_iou50_any_class"] = sum(
                any(iou(b, p["xyxy_px"]) >= 0.5 for p in proposals) for _, b in gt
            )
            record["gt_matched_iou30_any_class"] = sum(
                any(iou(b, p["xyxy_px"]) >= 0.3 for p in proposals) for _, b in gt
            )
            record["gt_boxes_xyxy"] = [[c, [round(v, 1) for v in b]] for c, b in gt]
        records.append(record)
        print(f"{path} {record['seconds']}s {len(proposals)} proposals", flush=True)
    summary = {
        "model": MODEL_ID,
        "prompt": PROMPT,
        "threshold": args.threshold,
        "max_area": args.max_area,
        "images": len(records),
        "total_seconds": round(time.time() - started, 1),
        "torch": torch.__version__,
        "note": "Machine proposals only; not validated annotations.",
    }
    args.out.write_text(json.dumps({"summary": summary, "records": records}, indent=1))
    print(json.dumps(summary))


if __name__ == "__main__":
    main()
