# L15C: conditions that remain before any YOLO training is authorised

**Status: training NO-GO.** No model has been trained on fastener data. Training is authorised only when every row below is closed, a `qualification.json` built from [qualification-yolo-fasteners.template.json](../evidence/ms02-l15c/qualification-yolo-fasteners.template.json) says GO for each gate, and you say so explicitly. The Colab notebook `evidence/ms02-l15c/colab_yolo_fasteners.ipynb` refuses to run otherwise (tested), and its test split stays locked behind a second approval.

| # | Condition | Status on 2026-12-22 (L15C.1) | Evidence or next step |
|---|---|---|---|
| 1 | **Class coverage exists in verified data** | PARTLY. Train-only coverage now exists: Bolt 2,123 boxes (Mendeley, mechanical fasteners), Nut 2,080, Screw 3,867, **Washer 286 from a single source**. Nothing exists for valid and test. | [l15c1-new-sources.md](l15c1-new-sources.md). Valid, test and a second Washer source can only come from the webcam set. |
| 2 | **Sources downloaded and verified** | DONE for the five. MVTec, Mendeley (GO), mechanical fasteners (GO conditional), Fastener Object Detection (NO-GO), Zenodo (NO-GO): SHA-256, licence, classes, annotations, duplicates verified; raw archives registered in DVC. | [l15c-source-qualification.md](l15c-source-qualification.md); `verify_source.py <id>` after each manual download. |
| 3 | **Taxonomy sign-off** | PARTLY; audit and the blind bolt/screw check are prepared ([l15c-taxonomy-validation.md](l15c-taxonomy-validation.md), CVAT project 20, two reviewers pending). MVTec type 008 decided as Screw after a visual check of 18 instances; MVTec regenerated (384 usable images). Roboflow `hex-washer` still undecided, Mendeley "bolt" classes not seen yet. Your written `taxonomy_signoff` is still required. | [l15c-source-qualification.md](l15c-source-qualification.md), `harmonized_academic/`. |
| 4 | **Rights and purpose** | PARTLY. Purpose decided on 2026-12-22: academic, non-commercial (`commercial_use: false`); MVTec-derived data and weights stay non-commercial. Still to sign: `source_rights_review`. Roboflow and Zenodo sets: rights chain unverified. Webcam: consent and ownership to confirm. | Record each decision in the receipt (`source_rights_review`, `commercial_use`, `non_commercial_sources`). |
| 5 | **Independent webcam set captured, annotated, reviewed** | OPEN, not started. Tools ready: `webcam_collection.py plan/init/validate/groups`, CVAT project 8 with guide, 600-part plan. **Pilot first**: 40 parts (10 per class) with its own plan and CVAT project 15, never reused (see the capture protocol). | [l15c-webcam-capture-protocol.md](l15c-webcam-capture-protocol.md). Two reviewers per image, disputes to a third. |
| 6 | **Sample sufficiency signed beforehand** | OPEN. Proposal: per class 75 train, 30 valid, 45 test independent parts (150 per class, 600 in all). Rationale in the capture protocol. | You sign the numbers before capture starts. |
| 7 | **Leakage-free partition, checked** | READY, to rerun on the final data. MVTec official splits (94 / 18 / 23 images) pass `dedup_group_split.py check`; duplicates inside MVTec (one consecutive pair, same split) and against ARG_FIXINGS_3 (0 pairs) known. Webcam groups are fixed by the plan before capture. | After capture: analyse all sources together, `cross_duplicates.py`, `merge_sources.py partition`, `check --heldout-sha256`, `assemble_yolo.py --require-webcam-eval`. |
| 8 | **Evaluation protocol frozen** | READY. mAP50 and mAP50-95, per-class precision, recall and F1 at a threshold chosen on validation only, confusion matrix, recall by object size, 95 % intervals resampling groups, per-source breakdown, locked test run once. 9 unit tests. | `yolo_eval.py`, notebook sections 6 to 9. |
| 9 | **Acceptance thresholds and latency budget signed** | OPEN. Per-class minimum recall and precision and a p95 latency on the target CPU must be written before training. | `thresholds` in the receipt. |
| 10 | **Ultralytics licence decision** | OPEN but verified: package 8.4.250 is AGPL-3.0, the Enterprise licence is the alternative ([l15c-yolo-license.md](l15c-yolo-license.md)). | `ultralytics_license_review`. |
| 11 | **Commercial intent decided** | DECIDED: academic, non-commercial. A commercially intended model could not use MVTec; the notebook asserts this. | `commercial_use`, `non_commercial_sources`. |
| 12 | **Training run authorised** | NO. | Your explicit approval, a GO receipt, the bundle digest, then one run per stage; stages compared on webcam validation only. |
| 13 | **Frozen models, volumes and MS07 principal untouched** | HOLDS. Frozen file fingerprints identical across this work; nothing trained. | `frozen_fingerprints.py --compare`. |

## Webcam simulation (technical, not evidence)

Without physical parts, the portal's Simulation mode streams 40 authorised local images through the existing WebSocket and MS02 (162 frames, 2.6 FPS, p95 310 ms, 0 errors), and CVAT project 21 rehearses the review. This lifts no condition: rows 5 and 6 (independent webcam set, sample sufficiency) stay OPEN. See [l15c-simulation-pilot.md](l15c-simulation-pilot.md).

## Exploratory run (prepared, not authorised)

Runbook with the exact ZIP and notebook paths, the six missing signatures and the local preflight: [l15c2-exploratory-runbook.md](l15c2-exploratory-runbook.md).

A separate notebook, bundle (train 2,313 and valid 496, no test, admissible sources only) and receipt exist for an exploration that supports no claim: [l15c-exploratory-training.md](l15c-exploratory-training.md). It does not replace any row above; the qualification still needs rows 5 to 12.

## Colab bundle preparation (done, nothing run)

`assemble_yolo.py` builds and self-verifies the bundle; `colab_receipt.py --bundle B.zip --assignments assignments.csv --template <template> --out draft.json` fills the digests (ZIP, assignments, `groups.csv`), `webcam_eval_only`, `non_commercial_sources` and the bundle facts **from the files**, and leaves every gate PENDING and `decision` NO-GO. `test_colab_bundle_flow.py` runs the notebook's real gate and upload cells against a synthetic bundle with a stubbed `google.colab`: an unsigned draft stops, a signed receipt passes, and a non-webcam image in valid, a group crossing splits, an altered file and an altered ZIP each stop the notebook.

**Colab bundle: not built, by design.** Its conditions are not met (no webcam capture, no Bolt or Washer, no signed gates), so no bundle was prepared for upload. The tooling is ready and tested end to end: `assemble_yolo.py` (with `--verify`), `dataset_stats.py`, `colab_receipt.py`. A research-only, all-train bundle of the 384 MVTec images builds and verifies (770 files) but is not a Colab candidate.

## What a GO receipt binds

Bundle ZIP SHA-256 (deterministic archive), `assignments.csv` and `groups.csv` digests, the validation-only operating threshold and checkpoint (`frozen.json` digest) before the test cell may run, the signed thresholds, the stage (webcam only, external plus webcam, or external pre-training then webcam fine-tuning), and the licence basis. A model that meets its minimums only on external or synthetic data, or misses one on the webcam test, stays experimental and is never promoted by the notebook.
