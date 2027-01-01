# L15C automatic pre-annotation gate (62 empty-label images)

Machine proposals are suggestions for a human reviewer. They are not annotations, are not merged into any label file, and must not be used for training. The dataset legal HOLD (Roboflow source rights, Ultralytics licence) and scientific NO-GO (62 blank labels, 2,070 polygon-derived boxes and 20 near-duplicate edges without human sign-off) are unchanged.

## Candidate and compatibility

- **Model:** `IDEA-Research/grounding-dino-tiny`, Apache-2.0 (Hugging Face model metadata, snapshot `a2bb814d`), 689 MB `model.safetensors`. Code via `transformers` 5.27.1 (Apache-2.0).
- **Local fit:** runs on CPU inside the existing `vq360-ms02:l15` image (torch 2.15 CPU, 4 cores, 4 GB limit) with `transformers` installed into a separate directory; no image was modified. Cost: about 22–28 s per image. The only downloads were the weights (659 MB) and `transformers` (278 MB), stored in the ignored `evidence/ms02-l15c/autolabel/`.
- **Prompt:** `a bolt. a nut. a screw. a washer.`, boxes ≥ 0.20, per-class NMS 0.5, boxes larger than 10 % of the image dropped.
- Scripts: [autolabel_groundingdino.py](../services/ms02-computer-vision/tools/autolabel_groundingdino.py) and [cvat_autolabel_import.py](../services/ms02-computer-vision/tools/cvat_autolabel_import.py).

## Pilot result: gate FAILED, full run not executed

- **10 representative queue images** (stratified by scene family and split, deterministic): 55 raw proposals; 46 remain after the size filter at 0.20, 11 at 0.25. Visual review: many "Washer" boxes cover the whole table or robot, other boxes sit on a multimeter, power supply and storage bins. A few real screws/nuts are hit.
- **Calibration on 10 already-labelled images** (297 derived boxes, which are themselves unvalidated): 2/297 matched at IoU ≥ 0.5 with the same class, 14/297 ignoring the class, 6 % proposal precision. The median target box covers 0.16 % of the image, far below what the tiny model resolves at its 800 px input. This is a resolution/density limit, not a prompt-wording issue.
- **Decision:** the 62-image run (about 30 CPU-minutes) was not launched because its output would be mostly noise. Re-entry options, none tried: tiled inference at higher resolution, a larger Grounding DINO or an open-vocabulary detector with a licence check, or a few-shot detector trained on human-validated boxes (only after the rights gate is resolved).

## CVAT (project 7, separate from project 5)

Project 5 and its tasks 13, 14, 15, 18, 19 are untouched (re-checked: 3,563 / 901 / 1,093 / 0 / 284 boxes). Project 7 `ARG_FIXINGS_3_v4 - grouped review + auto-proposal pilot (NOT VALIDATED)` has a `confidence` attribute on every label:

| Task | Content |
|---|---|
| 21 `PILOT 10 …proposals (gate FAILED - NOT VALIDATED)` | 10 images, 11 proposals ≥ 0.25; each carries its score in `confidence` (CVAT shows imported boxes as source `file`) |
| 22 `EMPTY 62 grouped by scene lane` | the 62 images, no boxes, ordered by lane: A robot-board frames (16), B workshop phone photos (39), C other (7). Lanes are visual groupings for batch review, not verdicts |
| 23 `NEAR DUPLICATES ordered by candidate group` | the 23 candidate-pair images in 7 groups (sizes 2,2,3,3,3,5,5) with a copy of the derived boxes; task 19 stays the reference |

`evidence/ms02-l15c/autolabel/cvat-work/triage.csv` lists each of the 62 images with split, lane, near-duplicate group (3 of the 62 belong to a group) and pilot result, with empty `reviewer_verdict` columns. Verdicts must be recorded in the existing review CSVs; ambiguous or negative candidates stay `uncertain` until a human decides.
