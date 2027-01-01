# L15C dataset remediation checkpoint

## Source and annotation preservation

The manually supplied `datasets/ARG_FIXINGS_3.v4i.yolov8.zip` remains the immutable source, SHA-256 `53d62d2931a09adadcf0bb93e13d959a7c8d270df0126f6c9dc40ee8d8342887` (88,883,817 bytes). It is CRC-checked and extracted separately to `datasets/arg_fixings_3_v4_yolo26/`. No source image or label has been edited.

The exact conversion check compares all derived YOLO boxes with the source box rows or the coordinate-wise min/max of source polygon points: 3,487 source boxes plus 2,070 source polygons, **5,557/5,557 derived boxes matched** with no numeric mismatches. This verifies the conversion arithmetic, not whether each rectangle is a suitable or complete annotation of the visible object.

## Human review queues

`prepare_yolo_human_review.py` writes spreadsheet-ready UTF-8 CSVs for:

- 62 empty label files, with `true_negative`, `unannotated_object` and `uncertain` as review outcomes and a field for corrected boxes in normalized coordinates;
- all 2,070 polygon rows, with source points and the derived `xyxy` rectangle side by side;
- all 20 cross-split dHash pairs, with relationship and shared group fields.

The generated contact sheets are under ignored local `evidence/ms02-l15c/arg-fixings-v4-human-review/`. Visual review shows a mixture: some empty images appear to be genuine scenery or blank robot-board frames; multiple workshop/table/bin images contain small hardware or plausible fasteners and need annotation review. The contact sheets cannot establish every object class at full resolution. No row is signed off as a final negative or complete annotation.

The 20 pair sheets show seven connected near-duplicate candidate components, including repeated robot/workbench scenes and fastener photo sequences. The review-only group manifest keeps each component within one candidate split, moving 11 images and yielding 193/41/40 images in train/valid/test. Every class still occurs in all three candidate splits. This is a leakage-reduction proposal based on visual similarity, not physical-part/session provenance. The exported CSV marks group confirmation pending and the original files/splits remain unchanged.

No corrected training dataset is released yet: human decisions for the empty labels, polygon boxes and pair groups are outstanding. The existing Colab package remains the old, explicit NO-GO review package and must not be uploaded for training.

## Provenance and licence decision

The v4 page lists 274 images and a CC BY 4.0 licence. The archive README only says “provided by a Roboflow user”; it does not identify the original image sources, capture sessions or rights chain. A page-level CC BY label is recorded, but cannot establish that every embedded image was properly licensed by the uploader. Decision: **legal NO-GO / HOLD for training and redistribution** until source-level authority, attribution and applicable third-party rights are documented. [Dataset v4](https://universe.roboflow.com/bolts/arg_fixings_3/dataset/4), [CC BY 4.0 deed](https://creativecommons.org/licenses/by/4.0/).

The project also needs its own Ultralytics decision. The vendor currently describes AGPL-3.0 for fully open use and Enterprise licensing for private/proprietary business use; no project licence receipt exists. [Ultralytics licence](https://www.ultralytics.com/license).

## Complementary physical collection with the RGB webcam

Collect new images only after confirming site/worker consent and ownership/permission. Use the RGB camera with a fixed mount, matte neutral background, stable diffuse light, locked focus/exposure/white balance after setup, and a scale target kept outside object boxes. Record camera ID, lens, resolution, exposure, lighting, lot, physical object IDs, operator, date/time and sequence. Capture several views per physical object plus empty-background controls, clutter, occlusion, size and finish variation. Keep all views of one physical item, burst, or session in one split group. Do not use adjacent webcam frames as independent test examples.

For each still, preserve the original capture bytes and SHA-256; create reviewed YOLO labels as sidecars. One reviewer draws boxes, a second checks every class and box edge, and disagreements are resolved before a dataset release. Keep consent, rights, metadata, label review and split manifests together. Allocate whole lots or sessions to train/validation/test, then compute image and perceptual duplicate checks. Test remains locked until validation decisions and model/licence gates are complete. A detection result is not a product-quality validation.
