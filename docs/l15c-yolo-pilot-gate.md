# L15C YOLO26n pilot gate

## Notebook review

The existing `evidence/ms02-l15c/colab_finetune.ipynb` is valid JSON with 13 cells and no executed outputs. It checks a `qualification.json` before accepting the dataset ZIP, requires dataset, licence, annotation, split and Ultralytics licence GO fields, verifies the approved bundle SHA-256, uses `yolo26n.pt`, requires CUDA, keeps test behind a separate approval, and records validation/test metrics. No notebook code was run and no training started.

## Pilot protocol (blocked until signed GO)

Use one academic pilot only after a written scope, rights basis, and reviewed bundle have been approved. The pilot uses YOLO26n, fixed seed 42, a pinned Ultralytics version, the approved bundle digest and recorded Colab GPU/runtime versions. Do not enable the test cell until checkpoint and operating threshold are frozen from train/validation.

### Entry criteria

- Rights holder, image-level provenance, attribution duties, academic-use scope, and Ultralytics terms are recorded as GO.
- All 62 blank labels have a human verdict; every missed object is added and every true negative is explicitly signed off.
- All 2,070 polygon-derived boxes have a human coverage/class decision; invalid or unresolved annotations are zero in the released candidate.
- All 20 near-duplicate edges have a reviewer decision and group IDs. Exact and perceptual duplicate checks show no group crossing train/validation/test.
- Partitioning uses whole physical-part/lot/session groups. Each of four classes has independent groups represented in train, validation, and locked test. Record the sample sufficiency rationale before training.
- Dataset, labels, group manifest, package and notebook hashes are frozen in the signed receipt. Conversion/export round trips preserve class IDs and boxes.
- Process owner signs target CPU latency and minimum per-class recall/precision criteria before starting the run.

### Report and stop criteria

Report mAP@[.50:.95], mAP@.50, per-class AP, precision and recall, confusion matrix, false-negative examples, counts, and target-CPU latency (median and p95). Compare with the frozen PatchCore operating baseline only for the stated detection task; do not represent object detection as product-quality validation.

Stop and keep the result experimental if any rights/review gate is missing, train/validation/test leakage appears, a class is absent from an independent split, a reproducibility hash differs, validation quality fails the pre-signed per-class thresholds, or target-CPU latency exceeds the pre-signed budget. Do not adjust thresholds on test. Evaluate the locked test once only after the candidate and operating point are frozen. A pilot result is not production approval; MS04 QA and separate MS02 governance remain required.

**Current decision: NO-GO.** The Roboflow source-rights chain and human review remain open. The pilot protocol is prepared only; no training or upload is authorized by this document.
