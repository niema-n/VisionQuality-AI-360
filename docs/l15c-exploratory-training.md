# L15C: exploratory Colab scenario and Washer strategy (prepared 2026-12-22, nothing run)

Distinct from the final qualification (`colab_yolo_fasteners.ipynb`, webcam valid and test). The exploration asks one question: on external, legally admitted, train-only data with grouped partitions, does the YOLO26n pipeline learn the four classes at all? Its answer supports no performance claim and no model is promoted.

| | Exploration | Qualification |
|---|---|---|
| Notebook | `colab_yolo_exploratory.ipynb` | `colab_yolo_fasteners.ipynb` |
| Valid | external, grouped (496 images), optimistic | independent webcam parts and sessions |
| Test | none, closed | webcam, locked, run once |
| Threshold | printed, chosen on valid, frozen nowhere | frozen on valid, bound by digest before test |
| Sources | MVTec, Mendeley, mechanical fasteners (only the three with a GO decision) | same, train only, plus the webcam set |
| Weights | never promoted (AGPL, MVTec non-commercial) | MS04 candidate only if the signed minimums pass |
| Receipt | `qualification-yolo-exploratory.template.json` | `qualification-yolo-fasteners.template.json` |

## Legal admissibility, enforced in code

`build_exploratory.py` refuses any source whose decision in `external_sources.json` is not GO, GO conditional or GO academic: Fastener Object Detection and Zenodo (NO-GO) and ARG_FIXINGS_3 (HOLD) cannot enter (tested), and `colab_receipt.py --exploratory` refuses them again. Admitted: Mendeley bolts (CC BY 4.0), mechanical fasteners (CC BY 4.0 declared, conditional on a written rights statement and the bolt/screw spot check, which the notebook gate requires when it is in the bundle) and MVTec Screws (CC BY-NC-SA, academic purpose recorded, so `non_commercial_sources` lists it and `commercial_use` is false). Use is academic and non-commercial; the YOLO licence is in [l15c-yolo-license.md](l15c-yolo-license.md).

## The bundle (built, verified, not uploaded)

`datasets/external/_exploratory/` (git-ignored; `bundle.zip` 124 MB, SHA-256 `a5aa201a...ca9577b672`, rebuilt by `build_exploratory.py --source ... --assignments assignments_research_grouped.csv --template qualification-yolo-exploratory.template.json`): 2,809 images, train 2,313 and valid 496, **the 496 test rows of the grouped partition dropped**; MVTec images shrunk to 960 px JPEG (normalised labels unchanged; the 254 MVTec images that are in train or valid replace 1.3 GB of PNG). The partition is the group-aware split of `_merged/`: no pixel group, no Roboflow photo copy crosses train and valid, and `assemble_yolo.py` verified the bundle (files exactly as listed, digests, no image in two splits).

| split | images | Bolt | Nut | Screw | Washer |
|---|---|---|---|---|---|
| train | 2,313 | 1,524 | 977 | 1,708 | 200 |
| valid | 496 | 328 | 541 | 1,056 | 43 |

Valid per source: mendeley 112, MVTec 126, mechanical fasteners 258. The receipt draft `qualification.draft.json` binds the digests and facts; every gate is PENDING and `decision` is NO-GO.

## Budget and stop criteria

- Model `yolo26n.pt`, `ultralytics==8.4.250`, imgsz 640, seed 42, batch 16, flips yes, rotation no (axis-aligned boxes).
- **Hard cap**: `time=1.5` hours (Ultralytics stops at the cap whatever the epoch), at most 60 epochs, `patience=15`. The gate refuses `max_hours` above 2 or more than 100 epochs. Colab speed is not known in advance; the cap, not an estimate, is the budget.
- **Manual stop**: valid mAP50 still under 0.05 after 10 epochs; a class never predicted; any sign that valid images appear in the training list.
- **Reported**: mAP50, mAP50-95, per-class precision, recall and F1, confusion matrix, per-source mAP50, group-bootstrap intervals, all under an EXPLORATORY banner. What would justify the next step: every class learned on valid, no source carrying the result alone, Washer not at zero. What would not: any number as a performance statement.

## Washer imbalance (train only)

Facts: Washer is 200 train boxes and 43 valid boxes, **all from the mechanical fasteners set** (one washer per photo, white paper, 360 px). It is 8.6 % of train images against 34 % Bolt, 27 % Nut and 36 % Screw. Valid Washer images come from the same setup as the train ones, so Washer metrics are a smoke test, not generalisation.

| Lever | Decision | Why |
|---|---|---|
| Repeat-factor sampling on the train list | **Yes**: `class_balance.py`, threshold 0.3, cap 3 | Washer images 200 to 371 (factor 1.86) for +8.5 % list length; bolt/screw/nut barely move. Thresholds 0.1 / 0.2 / 0.3 / 0.4 give 216 / 309 / 371 / 425. Repeating a file cannot move a group across a split. 5 tests. |
| Loss weights, focal loss | No | they re-weight the same 200 images; no diversity gain and a tuning knob without data |
| Augmentation | Keep the default mosaic, HSV and scale | mosaic puts Washers on other backgrounds; no copy-paste (detection) |
| Oversample valid or test | **Never** | the valid list is built from `valid/images` directly and never passes through the module |
| Synthetic washers | Not now | would be a new unreviewed source |
| More real Washers | **The real fix**: webcam pilot and capture (Washer is a quarter of the plan), ARG_FIXINGS_3 (1,313 Washer boxes) if its HOLD is lifted | diversity cannot be sampled into existence |

Review: `washer_strategy_review` is yours to sign. Until another Washer source exists, no Washer figure is a claim.

## Running it (only after you authorise it)

1. Sign the gates of the receipt: `exploratory_training_authorized` (in your own words), `source_rights_review`, `bolt_screw_spot_check` (needs the CVAT project 20 review), `ultralytics_license_review`, `washer_strategy_review`; copy the draft digests; rename to `qualification.json`.
2. In Colab, GPU runtime, run cell 1 with `qualification.json`, then upload `bundle.zip`.
3. Keep `exploratory_report.json` and its SHA-256. Do not export the checkpoint.

Verified without Colab: the gate and upload cells are run against a synthetic bundle (unsigned receipt stops; signed passes; a budget over the cap, a qualification flag, a commercial flag, a source not in the receipt, and an undeclared file each stop). Tests: `test_exploratory.py`.
