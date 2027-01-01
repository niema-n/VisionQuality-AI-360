# L15C real-photograph fastener data: sources, merge and leakage-free split

**Decision: no external source is downloaded or trained on yet.** The independent webcam capture set is the primary source and the only one that can support a claim on real parts. External sets are optional pre-training material, each behind its own gate. Searched 2026-12-21 on GitHub, Kaggle, Zenodo, Mendeley, Hugging Face and Roboflow Universe. No dataset was downloaded.

## What the search found

No source combines real photographs, the four classes (bolt, nut, screw, washer), multi-object scenes, bounding boxes, a licence that clearly covers the images and a YOLO export. Roboflow Universe refuses automated reading (HTTP 403), so its facts below come from search snippets and are marked *unverified*. Everything else was read from the source (Zenodo and Mendeley APIs, the MVTec page).

## Candidates (five)

| # | Source | Provenance and rights | Classes | Volume, scenes | Format and access |
|---|---|---|---|---|---|
| 1 | [MVTec Screws](https://www.mvtec.com/company/research/datasets/mvtec-screws) | Original publisher, peer-reviewed benchmark. CC BY-NC-SA 4.0, non-commercial (read on the page). | 13 types of screws and nuts; no washer or bolt class stated | 384 images, 4,426 oriented boxes, many parts per image on a wooden background (resolution not stated) | HALCON and COCO-like formats, oriented boxes; free download through a request form |
| 2 | [Zenodo 7504801, Mechanical Parts Dataset 2022](https://doi.org/10.5281/zenodo.7504801) | CC BY 4.0, open (API). The depositor states the images were "downloaded from various internet platforms": third-party rights are not covered by that licence. | bearing, bolt, gear, nut; no screw or washer | 2,250 images, 10,597 boxes (bolt 2,734, nut 3,102, bearing 2,099, gear 2,662) | YOLOv5, COCO and VOC archives of about 93 MB each; direct download, no account |
| 3 | [Mendeley kg6gc5sx7y, bolts in steel connections](https://doi.org/10.17632/kg6gc5sx7y.1) | Research authors, DOI, CC BY 4.0 (API); the article is submitted, not published. | bolts only | volume not stated; real photographs of bolted connections | YOLOv8; free download |
| 4 | Roboflow Universe, "Fastener Object Detection" ([automated-disassembly](https://universe.roboflow.com/automated-disassembly/fastener-object-detection)) | Community upload; CC BY 4.0 per snippet, *unverified*; origin of images unknown. | hex-bolt, hex-nut, hex-washer, several screw types (9 classes incl. a "null" class); "hex-washer" may mean a hex washer-head screw, to check | a fork lists 1,901 images, *unverified* | YOLO export; free Roboflow account |
| 5 | Roboflow Universe, "[mechanical fasteners](https://universe.roboflow.com/capstone-19miv/mechanical-fasteners)" (capstone) | Community upload; CC BY 4.0 per snippet, *unverified*; origin unknown. | screw, bolt, nut, washer | about 983 images, *unverified* | YOLO export; free Roboflow account |

Rejected, with reasons: ARG_FIXINGS_3 (suspended, rights unresolved); Edge Impulse 722959 (synthetic, 96 px, see [l15c-edge-impulse-722959.md](l15c-edge-impulse-722959.md)); `quailrobot/fasteners-v1-sample` on Hugging Face (synthetic, non-commercial, sold commercially); SDNET 2025 (defect states, no screws or washers, CSV and JSON labels); NPU-BOLT (bolts only, licence not found); Zenodo 18006923 (restricted access).

Reading across: rights are cleanest on 1 and 3 but they miss classes (1 lacks bolts and washers, 3 is bolts only); class coverage is best on 4 and 5 but their image rights are the same unverified chain that blocked ARG_FIXINGS_3; 2 is large but scraped. This is why no external set is the base.

## Strategy

1. **Base and evaluation: the project's webcam set.** Four classes, own rights, multi-object scenes, independent of every external source. All validation and test images come from it.
2. **External data is auxiliary and tiered.** Tier A (rights held by the authors): 3, and 1 for research-only. Tier B (scraped or community): 2, 4, 5, usable only after a rights review of each page and a recorded decision. Start with webcam-only, then compare "pre-train on external, fine-tune on webcam" against it on the webcam test set alone.
3. **Merge:** canonical classes Bolt, Nut, Screw, Washer. Mapping (to confirm visually before use): 2 bolt to Bolt, nut to Nut, and images that contain bearing or gear boxes are excluded rather than relabelled, otherwise unlabelled objects become false negatives; 3 bolt to Bolt; 4 hex-bolt to Bolt, hex-nut to Nut, every screw type to Screw, hex-washer only after checking, "null" dropped; 5 as named; 1 per its type list, after reading it. Licence of a merged set is the most restrictive of its parts: anything containing MVTec stays non-commercial, including the trained weights, so it is kept out of any commercially intended dataset. Keep a NOTICE with attributions.
4. **Leakage-free partition:**
   - Unit of split = group, never image. Webcam: a physical part, a burst and a capture session share one group (`webcam_collection.py groups`). External: source plus perceptual cluster.
   - Deduplicate across all sources first (SHA-256 plus difference hash): sets 2, 4 and 5 are likely to share the same internet images, and Roboflow-style file names appear in set 2.
   - External sources feed train only. Validation and test are whole webcam sessions, assigned with `dedup_group_split.py assign` after `analyze --provenance`. `check --heldout-sha256` must show no webcam image hash in the external training data.
   - Per-class sufficiency in validation and test (number of independent parts per class) is written down and signed before training.
   - Quality filters for external images: shorter side at least 480 px; flag boxes shorter than 12 px at the training size.
5. **Gate per source before any download:** licence text and page snapshot with date and hash, a written decision on the rights chain, attribution entry, a check for personal data, then your approval.

## Webcam collection with CVAT (prepared)

- CVAT project 8 "VisionQuality webcam - independent capture set" exists with the four labels, attributes `part_id`, `material`, `size`, `review` (drawn, reviewed_1, reviewed_2, disputed), and an annotation guide; no tasks, no images. Projects 5 and 7 are untouched. Created and kept idempotent by [cvat_webcam_setup.py](../services/ms02-computer-vision/tools/cvat_webcam_setup.py) (`--images` and `--task` add one task per validated session).
- [webcam_collection.py](../services/ms02-computer-vision/tools/webcam_collection.py): `template` writes the capture manifest (image, SHA-256, part, burst, session, lot, UTC time, operator, camera, resolution, exposure, white balance, focus lock, lighting, background, scale target outside boxes, scene type, consent reference); `validate` checks files, hashes, duplicates, minimum 720 px side, required fields, at least 10 % empty controls and 40 % multi-object scenes; `groups` writes the provenance file for the split tool. 6 tests pass.
- Capture rules stay those of [l15c-dataset-remediation.md](l15c-dataset-remediation.md): fixed mount, matte neutral background, locked focus, exposure and white balance, scale target outside boxes, several views per part, empty and cluttered controls, whole parts and sessions in one split. Confirm site and worker consent first.
- Suggested first batch for sign-off (not yet agreed): several hundred images, at least 20 distinct physical parts per class, validation and test as whole sessions.

## Open decisions for you

Approve or reject each external source for the gate in item 5; confirm the capture sizes and the consent basis; confirm whether the dataset must stay usable commercially (it excludes MVTec).

> **Correction after downloading MVTec Screws v1.1** (see [l15c-source-qualification.md](l15c-source-qualification.md)): its categories are `type_001` to `type_013`, it has 4,427 boxes, and it contains **no Bolt and no Washer** (the "bolt" of older README copies is a hexagon-socket button-head screw, mapped to Screw and flagged as contested). The Mendeley archive cannot be fetched by a script (Cloudflare challenge) and must be downloaded in a browser. Bolt versus Screw is decided by a multi-cue list, not by thread length alone.
