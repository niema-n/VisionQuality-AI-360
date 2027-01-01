# L15C.1: the four new archives, qualification and decisions (2026-12-22)

Training stays NO-GO. Nothing was trained, no archive or dataset was deleted, nothing was pushed, the frozen artefacts (35 files) and the MVTec AD anomaly folders `datasets/bottle`, `metal_nut`, `screw` (357, 430 and 601 files, unchanged tree digests) are untouched. The use decision of [l15c-source-qualification.md](l15c-source-qualification.md) holds: academic, non-commercial.

## Decisions per source

| Source | Decision | Usable after harmonisation | Why |
|---|---|---|---|
| Mendeley bolts (Roboflow v4, CC BY 4.0) | **GO, train only** | 768 of 778 images, 1,776 Bolt | Only verified Bolt source; the SHA-256 matches the published value. 10 images without a box are quarantined. |
| Roboflow mechanical fasteners (capstone-19miv v4, CC BY 4.0) | **GO conditional, train only** | 2,153 images: bolt 347, nut 702, screw 818, washer 286 | Only verified Washer source. Conditions below. |
| MVTec Screws v1.1 (CC BY-NC-SA 4.0) | GO academic, train only | 384 images: Nut 1,378, Screw 3,049 | Unchanged, `harmonized_academic/`. |
| Roboflow Fastener Object Detection (v1) | **NO-GO** | 106 of 1,901 images | 1,352 of 1,505 boxes are class `undefined` (screws, bolt heads, nuts at random); the export has no hex-nut and no hex-washer class. 910 images have no box at all. |
| Zenodo 7504801 Mechanical Parts (COCO) | **NO-GO** | 352 of 2,249 images | Licence in the files is CC BY-NC-SA 4.0 (the record text says CC BY); scraped shop photos with seller watermarks; `Bolt` mixes socket-head, button-head and machine screws that the decision list calls Screw; piles of nuts carry one box. |
| ARG_FIXINGS_3 v4 | **HOLD unchanged** | assessed only: 212 of 274 images | See the rehabilitation dossier. |

Conditions on Roboflow mechanical fasteners: one part per photo on white paper, 360 px (the README says 640), 983 original photos tripled by augmentation; "bolt" is a short hex-head bolt and "screw" a long thin threaded part, a length cut that does not follow the project's head and drive decision list. Before it enters a bundle: 30 random bolt and 30 screw boxes checked by a person against the decision list, and a written statement of the source rights (camera photos by the uploader, CC BY 4.0 declared, not verifiable). It stays train only, never valid or test.

Mendeley caveats: Roboflow tripled the training images (flip, 90 degree turn), many boxes are very small bolt heads in a steel-beam scene, and some product photos look scraped (2 of them are also in the Zenodo set, see duplicates). The authors' own beam photos are the strong part.

## Qualification evidence

| Check | Mendeley | RF mech. fasteners | RF Fastener OD | Zenodo |
|---|---|---|---|---|
| Archive bytes / SHA-256 | 35,172,022 / `c267fca2...b12a03e3` (published) | 32,937,958 / `ae94ea8d...1b2da737` | 122,678,332 / `7da90044...f2118e81` | 92,749,519 (RAR) / `60c79280...9ecf5482` |
| Integrity | zip test ok, 1,568 members | zip test ok, 4,315 | zip test ok, 3,814 | RAR listed first, no link or escaping path, 2,256 members |
| Licence lines | README and `data.yaml`: CC BY 4.0 | same | same | none in the archive; COCO `licenses`: BY-NC-SA 4.0 |
| Images (train / valid / test) | 778 (684 / 63 / 31) | 2,153 (1,755 / 398 / 0) | 1,901 (1,333 / 383 / 185) | 2,250 listed, 2,249 on disk (1,800 / 225 / 225) |
| Boxes | 1,776 (99 polygon rows) | 2,153, one per image | 1,505 (477 polygon rows) | 10,599 listed |
| Resolution | 640 x 640 | 360 x 360 | 640 x 640, stretched | 640 x 640 |
| Annotation problems found | none; 10 images unlabelled | none | 1,352 ambiguous boxes, 910 images unlabelled | 1 label whose image is missing (see below), 1,287 images with bearing or gear, 610 with an ambiguous bolt |

Zenodo's missing image: its file name is over 200 characters and cannot be extracted under the Windows path limit; the COCO file lists it with 2 boxes (10,599 - 2 = 10,597, the number on the record). It is the only difference and does not change the decision.

Extraction is in separate folders under `datasets/external/<id>/extracted` with the archive and its `.sha256` beside it (the originals stay in Downloads). RAR support was added to `verify_source.py` through libarchive's `tar` (members and links checked before extraction). The raw archives are also registered with DVC in `services/ms03-data-engineering/tracking/detection-<id>/` (pointer, config, `release.json`); a restore from the local remote with the network off gave the same SHA-256 for all four.

## Harmonisation and annotation checks

[harmonize_source.py](../services/ms02-computer-vision/tools/harmonize_source.py) (6 tests) maps any source of `external_sources.json` to Bolt, Nut, Screw, Washer and writes, per source, `images/`, `labels/`, `quarantine/` with a reason per image, `ambiguous_boxes.csv`, `annotation_issues.csv` (missing label, non-positive or outside box, tiny box, duplicate box, conflicting overlapping classes), `provenance.csv` and `groups.csv`. A class mapped to `AMBIGUOUS` (never to a guess) quarantines its images. Reports are in each `harmonized/harmonization_report.json`; every source folder is git-ignored and can be rebuilt.

## Duplicates

- Between sources (six sets, 7,739 images, flip and rotation invariant difference hash, Hamming at most 6): 0 byte-identical files and 969 near candidates. A plain-background hash is fooled by a bolt on white paper, so each candidate was re-checked on the pixels (best correlation of 8 orientations, threshold 0.9): **4 confirmed pairs**, 2 Mendeley-Zenodo (mirrored shop photos), 1 mechanical fasteners-Fastener OD, 1 Fastener OD-Zenodo. None involves two GO sources, and ARG_FIXINGS_3 has no confirmed duplicate with any of the four. Files in `evidence/ms02-l15c/sources/inv/` (git-ignored).
- Inside a source: Roboflow copies of one photo share the file name before `.rf.`, so they form a group (provenance). Near-duplicate joining needs pixel agreement of 0.99; looser thresholds chained every white-paper photo into one 1,072-image group. Mendeley: 768 images in 305 groups, mechanical fasteners: 2,153 images in 876 groups. The contributors' own splits are not used: some groups span them (Mendeley 4 groups and 19 images, mechanical fasteners 20 groups and 140 images).

## Partitions (external data is train only by project rule)

`datasets/external/_merged/`: `assignments_project_policy.csv` puts all 3,305 usable GO images in train (3,305 images, 1,564 groups, `dedup_group_split check` ok); `assignments_research_grouped.csv` is a group-aware 70 / 15 / 15 split (2,313 / 496 / 496, check ok) **for development sanity checks only**, never for a claim, because its valid and test are not webcam. Both pass the Pandera checks of [detection_release.py](../services/ms03-data-engineering/tools/detection_release.py) (MS03's Pandera approach: strict schemas for provenance, groups, labels and assignments, no group across partitions, no byte-identical image in two partitions, 5 tests); the schema check found and made me fix a real defect (MVTec `groups_usable.csv` carried the file-name guess `screws` as class).

Statistics (project policy, boxes per class and source):

| source | images | groups | Bolt | Nut | Screw | Washer |
|---|---|---|---|---|---|---|
| mendeley | 768 | 305 | 1,776 | 0 | 0 | 0 |
| rf_mech | 2,153 | 876 | 347 | 702 | 818 | 286 |
| mvtec | 384 | 383 | 0 | 1,378 | 3,049 | 0 |
| **total** | 3,305 | 1,564 | 2,123 | 2,080 | 3,867 | 286 |

Washer rests on one source and one setup. Valid and test would need webcam images of all four classes: none exist, so there is no evaluation set (the research split's per-split tables are in `stats_research_grouped.md`).

## ARG_FIXINGS_3: rehabilitation dossier (quarantine not lifted)

Read-only assessment with the same tool: 274 images, 212 usable and 62 with an empty label file, 5,557 boxes (Bolt 1,645, Nut 1,615, Screw 984, Washer 1,313), 1 tiny box, 174 groups (56 images in multi-image groups), no ambiguous class, 0 confirmed duplicates with the four new sources. What it shows: the annotation quality is better than the Roboflow sets above and it is the richest Washer and Nut source. What still blocks it: the same unverifiable rights as every Roboflow upload (declared CC BY 4.0, image origin unknown), the 62 empty images and 2,070 polygon-derived boxes that need the human review already prepared in CVAT projects 5 and 7, and the Ultralytics licence decision. Cheapest way to lift the HOLD: you decide that a declared CC BY 4.0 on a Roboflow upload is acceptable for academic use (the same standard applied to mechanical fasteners above), then finish the human review. The decision is yours; no file of ARG was changed.

## CVAT

New projects, original class names, boxes only (polygons become their enclosing rectangle), tasks of 100 images, counts verified through the API:

| Project | Source | Tasks | Images | Shapes |
|---|---|---|---|---|
| 16 | Mendeley bolts, GO | 8 | 778 | 1,776 |
| 17 | Roboflow mechanical fasteners, GO conditional | 22 | 2,153 | 2,153 |
| 18 | Roboflow Fastener Object Detection, NO-GO (relabel review only) | 20 | 1,901 | 1,505 |
| 19 | Zenodo Mechanical Parts, NO-GO (review only) | 23 | 2,249 | 10,597 |

Review to do by a person: project 17, the 30 + 30 bolt and screw spot check; project 16, box coverage of small bolt heads (a few tasks); projects 18 and 19 only if you want to rescue them by relabelling (project 18: the 1,352 `undefined` boxes).

## Colab bundle: not prepared

Conditions not met: no webcam valid or test set (the evaluation set must be webcam only), no Washer outside one source, rights and taxonomy sign-offs unsigned, Ultralytics licence decision open, thresholds unsigned. The tooling is ready: `harmonize_source.py`, `cross_duplicates.py --confirm`, `merge_sources.py combine|partition`, `assemble_yolo.py` with `--quarantine` and `--verify`, `detection_release.py`, `dataset_stats.py`, `colab_receipt.py`.

## Human validations still needed

1. Written source-rights statements for Mendeley (scraped product photos in part), mechanical fasteners and ARG.
2. The bolt/screw spot check of mechanical fasteners (CVAT project 17).
3. Webcam pilot (10 parts per class) and then the 600-part capture: the only way to a valid, test and a second Washer source.
4. Ultralytics licence, thresholds, sample sizes, and your decision on ARG.
