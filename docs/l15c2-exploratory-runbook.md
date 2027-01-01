# L15C.2: exploratory YOLO training on Colab, runbook (checked 2026-12-22, nothing run)

Exploration, not qualification. It answers one question (does the YOLO26n pipeline learn the four classes on external, admitted, train-only data with grouped partitions?) and supports no performance claim. Context: [l15c-exploratory-training.md](l15c-exploratory-training.md). The simulation is **closed as a technical GO** ([l15c-simulation-pilot.md](l15c-simulation-pilot.md)); the physical collection stays pending and does not block this run.

> **Update:** the Google Colab route below is not used. This machine has no NVIDIA GPU, so the exploration runs on the local CPU: [l15c2-local-cpu.md](l15c2-local-cpu.md). The signatures and the data checks on this page still apply unchanged.

## Exact files

| What | Path | Size / SHA-256 |
|---|---|---|
| **ZIP to upload in Colab** | `<repo>\datasets\external\_exploratory\bundle.zip` | 124,370,991 bytes, `a5aa201a11e132aed1b5c8829b48c98669cc81778d50ce7072881eca9577b672` (also in `bundle.zip.sha256`) |
| **Notebook to open in Colab** | `<repo>\evidence\ms02-l15c\colab_yolo_exploratory.ipynb` | 17 cells, no output, `94801a92d6dd77d47e808c3a52ded81a006ab7df6d916f67eae981f985436846` |
| Receipt to sign (a copy, never the draft) | draft: `...\datasets\external\_exploratory\qualification.draft.json`; save the signed copy as `qualification.json` next to it | digests already bound |
| Partition file the receipt binds | `...\datasets\external\_exploratory\assignments_exploratory.csv` | `00a337a1...bedbc8e` |

## Verified today

`exploratory_preflight.py` re-checks on this machine what the notebook will check (12 tests with a real bundle fixture). On the real bundle it reports **no blocking problem**: ZIP SHA-256 equals the receipt; 5,621 files exactly as listed, every image and label digest correct; `groups.csv` digest equals the receipt; **train 2,313 and valid 496 only, no test split**; 1,214 groups, none crossing train and valid; sources Mendeley 659, MVTec 254, mechanical fasteners 1,896, all admissible (decisions GO, GO academic, GO conditional); no SIM-, PILOT- or TECH- name; the notebook is unexecuted, compiles, and embeds `yolo_eval.py` and `class_balance.py` byte for byte. Budget in the receipt: **1.5 GPU hours hard cap** (`time`), 60 epochs at most, patience 15, imgsz 640, batch 16, seed 42; the gate refuses more than 2 hours or 100 epochs. It also reports **6 pending items**, below.

## Missing signatures and validations (exactly)

`ready` stays false until a person writes each of these. Nothing is pre-filled and nothing can be filled by a tool.

| # | Field of `qualification.json` | Who | What must exist first | Where |
|---|---|---|---|---|
| 1 | `exploratory_training_authorized` = `GO` | you, in your own words, kept with the receipt | your decision to run the exploration | not in Git |
| 2 | `source_rights_review` = `GO` | you | a written statement per admitted source: Mendeley bolts (CC BY 4.0; part of its product photos look scraped, 2 are also in the rejected Zenodo set), mechanical fasteners (CC BY 4.0 declared by the uploader, image rights not verifiable), MVTec Screws (CC BY-NC-SA 4.0, purpose recorded as academic and non-commercial) | [l15c1-new-sources.md](l15c1-new-sources.md) |
| 3 | `bolt_screw_spot_check` = `GO` | two reviewers, then you | the blind review done in CVAT project 20 (tasks 126 and 127: **60 boxes each, 0 decided today**) and `bolt_screw_review.py score` giving **PASS** (at most 3 of 30 per class off); preflight refuses a GO without a PASS report | [l15c-taxonomy-validation.md](l15c-taxonomy-validation.md) |
| 4 | `ultralytics_license_review` = `GO` | you | AGPL-3.0 accepted for this academic exploration (ultralytics 8.4.250, verified) | [l15c-yolo-license.md](l15c-yolo-license.md) |
| 5 | `washer_strategy_review` = `GO` | you | repeat-factor sampling threshold 0.3, cap 3, train only; Washer metrics read as a smoke test | [l15c-exploratory-training.md](l15c-exploratory-training.md) |
| 6 | `decision` = `GO` | you, last | items 1 to 5 | |

If the spot check **fails**, or you refuse the mechanical fasteners set, rebuild without it (`build_exploratory.py` without that source and with `sources_admitted` updated): there is then no Washer at all, and the run can still check Bolt, Nut and Screw. Not signed and not part of this run (they belong to the final qualification): `taxonomy_signoff`, thresholds, the webcam valid and test sets. Optional and unprepared: a 20-box check of Mendeley's standalone product photos.

## Procedure

1. **Local, before Colab**
   - Review project 20 (two people, blind), then `python services/ms02-computer-vision/tools/bolt_screw_review.py score --out evidence/ms02-l15c/spot-check --password-file <file>`; it writes `evidence/ms02-l15c/spot-check/report.json`.
   - Copy the draft to `qualification.json` and edit only the six fields above.
   - `python services/ms02-computer-vision/tools/exploratory_preflight.py --bundle datasets/external/_exploratory/bundle.zip --receipt datasets/external/_exploratory/qualification.json --assignments datasets/external/_exploratory/assignments_exploratory.csv --notebook evidence/ms02-l15c/colab_yolo_exploratory.ipynb --spot-report evidence/ms02-l15c/spot-check/report.json --simulation-pack datasets/external/_simulation/pack`
   - Go to Colab only when it prints `"ready": true` (exit code 0).
2. **Colab**
   - https://colab.research.google.com, File, Upload notebook, choose the `.ipynb` above. Runtime, Change runtime type, **GPU**.
   - In the Files panel, upload `qualification.json` into `/content` (the gate reads it before anything else).
   - Run cell 1 (gate): it must end with `Gates passed; EXPLORATORY run`. Run cell 2: a dialog asks for the ZIP, choose `bundle.zip`; it must end with `Bundle verified: 5621 files; 2809 images; 1214 groups; train and valid only`.
   - Run the remaining cells in order. Training stops by itself at the 1.5 h cap, 60 epochs, or 15 epochs without progress.
3. **Stop at once** if valid mAP50 is still under 0.05 after 10 epochs, a class is never predicted, or the printed train list is not about 2,509 paths for 2,313 images.
4. **After**: download `/content/exploratory_report.json` and note its SHA-256; disconnect the runtime. Do not export the checkpoint to MS04, do not compare it with the frozen PatchCore models, do not quote the numbers as performance.

## Separation of data (verified)

| Data | Where it lives | What keeps it apart |
|---|---|---|
| Simulation pack (40 images, `SIM-`) | `datasets/external/_simulation/pack`, CVAT project 21 | `SIM-` names are excluded like the pilot by `webcam_collection`, rejected by `validate --plan`, and blocked by the preflight; never scored |
| Real pilot and final webcam sets | none exist; CVAT projects 15 and 8 hold **0 tasks** | the bundle builder refuses non-webcam images in valid or test (`--require-webcam-eval`); no `captures/` folder exists |
| Exploratory train and valid | `_exploratory/bundle.zip` | grouped partition, test rows dropped, sources admitted by code |
| Exploratory test | none | the 496 test rows of the grouped partition were dropped and the notebook refuses a test split |
| Final qualification valid and test | to be captured | webcam only, plan fixed before capture |

One fact to know, not a fault: 35 of the 40 simulation images are byte-identical copies of images that are in the exploratory bundle (29 in train, 6 in valid), because both draw on the same authorised sources. It does not matter while the simulation scores nothing; it would matter if anyone evaluated a model on the pack, which is why the pack is never an evaluation set.
