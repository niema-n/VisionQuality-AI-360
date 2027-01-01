# L15C source qualification, taxonomy and merge preparation

Verified on 2026-12-21, decisions recorded on 2026-12-22. **Intended use: academic, non-commercial research.** MVTec Screws v1.1 was downloaded and checked; the Mendeley bolts archive could not be downloaded automatically (below). Nothing was trained on external data. Machine-readable definitions: [external_sources.json](../services/ms02-computer-vision/tools/external_sources.json).

## MVTec Screws v1.1: downloaded and verified, GO for non-commercial research

| Check | Result |
|---|---|
| Source | Official link on [MVTec's page](https://www.mvtec.com/company/research/datasets/mvtec-screws/downloads): `https://mvtec-datasets.com/datasets/mvtec_screws/v1.1/mvtec_screws_v1.1.tar.gz`, free, no form. |
| Fingerprint | 1,361,650,265 bytes, SHA-256 `cfcdfb0e571ce6079e0c05d060cfb86d6e10563a50ee7aa289a9dd8aa8895add` (MVTec publishes none; recorded here and in `datasets/external/mvtec_screws/*.sha256`). The archive has no link or path-escape member and was extracted with Python's `data` filter into a new folder. |
| Licence | The README inside the archive and the JSON both state CC BY-NC-SA 4.0 for images and annotations: attribution, **non-commercial**, share-alike for derived data. Commercial use needs MVTec's agreement. Citation required: Ulrich, Follmann, Neudeck, Technisches Messen, 2019, DOI 10.1515/teme-2019-0076. |
| Content | 384 images, all 1920 x 1440 px, 13 categories, **4,427** boxes (the page says 4,426), 7 to 18 objects per image (median 12). Every image file exists, no centre outside its image, no non-positive size. The official splits (269 / 55 / 60 images) do not overlap. |
| Duplicates | SHA-256: no identical files. Difference hash (Hamming at most 6): one pair, `screws_245.png` and `screws_246.png` (distance 3), consecutive shots of one scene, both in the official test split. A random re-split must keep them together. |
| Categories | **Changed in v1.1**: the names are now `type_001` to `type_013`, not descriptive names as in older copies of the README. Identified on contact sheets of six instances per type (see Taxonomy). |
| Box format | README: `(row, col, width, height, phi)`, `width` along the orientation, `phi` in radians, counter-clockwise on screen from the column axis; the first value is the **row**. An overlay of the computed rectangles on a real image follows the parts exactly, which validates the convention and corrected my earlier assumption (x first). |
| Limits | One lab, one wooden background, no washer, no unambiguous bolt; axis-aligned boxes around rotated parts are looser than the oriented ones. |

**Use decision (2026-12-22): academic and non-commercial.** MVTec data, every dataset derived from it and every weight trained on it are used for research only. `commercial_use` is `false` in the receipt template and `external_sources.json` records `intended_use`; a commercially intended model would have to be rebuilt without MVTec (`assemble_yolo.py --forbid-source mvtec`). Ultralytics is AGPL-3.0, which is compatible with this purpose; the notebook still asks for a written licence review.

Obligations to keep: attribution and citation in any report, CC BY-NC-SA 4.0 on any derived dataset, and the dataset kept out of every commercially intended dataset or model (weights trained on it should be treated as non-commercial).

## Mendeley bolts (kg6gc5sx7y): GO for academic use once downloaded by hand, not downloaded

Mendeley protects the file with a Cloudflare challenge (HTTP 403, header `Cf-Mitigated: challenge`) that blocks any non-browser client. I did not try to get around it. Download it in a browser: open <https://data.mendeley.com/datasets/kg6gc5sx7y/1> and use "Download All" (35 MB), or the direct file link `https://data.mendeley.com/public-files/datasets/kg6gc5sx7y/files/f7fff15a-3505-4b16-95fa-32ac47a2b785/file_downloaded`, saving as `datasets/external/mendeley_bolts/BEAM_BOLT_ARTICLE.v4i.yolov8.zip`.

Then run `python services/ms02-computer-vision/tools/verify_source.py mendeley_bolts` (checks the SHA-256 `c267fca27282b353536b98e967ef5fa46eec752b7a530ce2fb97aff1b12a03e3` and the size 35,172,022 from the Mendeley API, unzips into a new folder, prints licence files, classes, counts and duplicates). Licence per the API: CC BY 4.0 (credit the authors, link the licence, indicate changes). Authors R. Correia and R. Carvalho; the associated article is unpublished; the `.v4i.yolov8` name shows a Roboflow v4 export, so expect possible augmented copies. Domain: bolted steel connections, bolts only.

## Taxonomy: bolt, screw, nut, washer

Thread length alone does not decide Bolt versus Screw: ISO 4014 and ISO 4017 hexagon fasteners differ mainly by thread length, but head, drive, point, intended assembly and context carry as much information. Decision list used for labelling, in order:

1. **Drive and head.** A recess drive (slot, Phillips or Pozidriv, Torx, hexagon socket) on a countersunk, pan, button, cheese or round head means **Screw** (ISO 7380 button-head socket screws, ISO 4762 socket cap screws, wood and chipboard screws, self-tapping and machine screws), whatever the thread length.
2. **Point and thread form.** A sharp point, a wood or self-tapping thread, or a coarse thread made to cut into material means **Screw**.
3. **Wrench heads made for a nut.** Hexagon, square, flange, carriage, eye and U fasteners with a blunt end are **Bolt** when a nut is paired, or the shank has a plain unthreaded grip, or the type is carriage, eye or U. A fully threaded hexagon-head part seen alone is by designation (ISO 4017) a Screw, but the cues are weak: mark it `review=disputed`.
4. **Context.** A nut or washer in the same photograph does not prove pairing; use it only with another cue.
5. **Nut** is internally threaded (hexagon, square, wing, lock, large or thin); **Washer** is a flat or spring ring, labelled separately even when seated on a bolt.
6. When two cues conflict, `review=disputed`; never guess. The CVAT guide of the webcam project carries these rules.

### MVTec v1.1 types (checked visually)

| Types | What they are | Class |
|---|---|---|
| 001 to 006 | wood and chipboard screws with countersunk drive heads and pointed tips (brass, grey, stainless, black oxide) | Screw |
| 007, 009, 010, 011 | hexagon nuts of four sizes or finishes | Nut |
| 008 | black button-head, hexagon-socket fastener, called "bolt" in older README copies | **Screw, decided 2026-12-22** after a second visual check of 18 random instances (see below) |
| 012, 013 | small pan-head machine screws | Screw |

So MVTec v1.1 contributes **no Bolt and no Washer**.

**Type 008, visual evidence.** 18 random instances across the images, next to rows of types 012 and 013: a low domed button head with a flange (collar), a hexagon-socket recess, a threaded shank over most of its length ending bluntly, black oxide finish, M5 to M6 size, never paired with a nut in any crop. Types 012 and 013 are small pan-head machine screws with Phillips or Torx drives. The decision rests on head and drive (ISO 7380 is the hexagon-socket button head **screw**), not on thread length, which is how the older README arrived at "bolt". It was the only contested type; it is now `Screw` in `external_sources.json`. To reverse it, run the harmoniser with `--type-008 quarantine|bolt|ignore`; the originals are never touched. If you later decide a flanged hexagon-socket fastener is a Bolt for this project, only this one mapping changes.

| Other sources | Mapping | Open point |
|---|---|---|
| Mendeley bolts | bolt to Bolt | class names unknown until `data.yaml` is read; apply the same decision list to what is called bolt |
| Zenodo mechanical parts | bolt to Bolt, nut to Nut; images with bearing or gear boxes excluded | rights chain; names from the record text |
| Roboflow Fastener Object Detection | hex-bolt to Bolt, hex-nut to Nut, screw types to Screw, "null" dropped, **hex-washer to decide** | may be a hex washer-head screw: look at 20 images |
| Roboflow mechanical fasteners | screw, bolt, nut, washer as named | names from a snippet; apply the decision list to "bolt" |

## Harmonisation (MVTec v1.1, run)

[harmonize_mvtec.py](../services/ms02-computer-vision/tools/harmonize_mvtec.py) (6 tests) writes into `datasets/external/mvtec_screws/harmonized/` (git-ignored, hard-linked images):

- `hbb/`: axis-aligned YOLO boxes of the four classes, derived; `obb/`: the original oriented boxes as YOLO-OBB corners; `obb_original.csv`: all 4,427 original annotations unchanged (row, col, width, height, phi); annotation file SHA-256 `3615628a...e8d81`.
- The contested type 008 is **isolated**: its 367 boxes are in `ambiguous_boxes.csv` and the 249 images that contain one are in `quarantine.csv`, kept out of every partition. That leaves **135 usable images** with 1,378 Nut and 2,682 Screw boxes, and no Bolt or Washer. Because the contested type touches 65 % of the images, the decision matters: `--type-008 screw|bolt|ignore` resolves it without touching the originals.

**Regenerated with the decision (2026-12-22)** into `datasets/external/mvtec_screws/harmonized_academic/` (`--type-008 screw`): 384 usable images, 0 in quarantine, 4,427 boxes (Nut 1,378, Screw 3,049, no Bolt, no Washer). Official splits 269 / 55 / 60 images pass `dedup_group_split.py check` (no group or duplicate across splits). The earlier `harmonized/` folder (quarantine variant) is kept for comparison.

**Provisional YAML removed.** The old `hbb/data.yaml` and `obb/data.yaml` pointed `train` and `val` at the same `images/` folder, which would validate on training images. The harmoniser now writes no YAML (a `README.txt` says why), and in quarantine mode the quarantined images exist only under `quarantine/images`, not in `hbb/` or `obb/`. Training data comes only from `assemble_yolo.py`, which writes `train: train/images`, `val: valid/images`, `test: test/images`.

## Duplicates

[cross_duplicates.py](../services/ms02-computer-vision/tools/cross_duplicates.py) (4 tests) compares fingerprints (SHA-256 and 64-bit difference hash, Hamming at most 6) inside and between datasets:

| Check | Result |
|---|---|
| Inside MVTec | no identical files; one near pair, `screws_245.png` and `screws_246.png` (consecutive shots), both in the official test split |
| Inside ARG_FIXINGS_3 (suspended) | 58 of 274 images in multi-image groups at this threshold |
| MVTec against ARG_FIXINGS_3 | 0 pairs |
| MVTec against Mendeley, Roboflow, Zenodo | not possible yet: not downloaded. Scraped sets are expected to overlap each other; run the tool as soon as they exist. |

## Partitions

- MVTec official splits minus the quarantine: **94 train / 18 valid / 23 test** images (Nut 400 / 67 / 87, Screw 580 / 114 / 138 boxes); `dedup_group_split.py check` reports no group across splits and no duplicate across splits. This is a research benchmark protocol for MVTec alone.
- Quarantine guarantee: `assemble_yolo.py --quarantine NAME=quarantine.csv` refuses any assigned image listed there **by name or by content** (SHA-256 of the quarantined file, so a renamed copy is caught), and every build ends with `verify_bundle`, also runnable alone with `assemble_yolo.py --verify BUNDLE_DIR`. It proves: the files on disk are exactly the files of `bundle_manifest.json` (an undeclared, missing or altered file fails, and a file listed but unknown to the builder's `dataset_manifest.json` fails even if the listing was rewritten); every image and label matches the digest the builder recorded (an edited annotation fails even after the listing is rewritten) and each label line is class 0-3 with four values in [0, 1]; no image name or content hash in two splits; `data.yaml` sends the three splits to three different folders; no quarantined image by name or by recorded content hash. 10 tests, including a forger who rewrites the listing. A pilot capture is excluded the same way (`webcam_collection.py pilot-exclude`). Tests: 3 new ones in `test_assemble_yolo.py`.
- The project rule is stricter: external images are train only; validation and test are webcam sessions chosen by the capture plan before any capture, so a part or session cannot straddle splits. [assemble_yolo.py](../services/ms02-computer-vision/tools/assemble_yolo.py) (6 tests) builds the bundle, refuses any non-webcam image in valid or test with `--require-webcam-eval`, can refuse a source outright (`--forbid-source mvtec` for a commercially intended model), writes `groups.csv`, per-file SHA-256 and a deterministic ZIP.

## CVAT import

[cvat_source_import.py](../services/ms02-computer-vision/tools/cvat_source_import.py) imports each source into its own CVAT project with its **original** class names and the licence in the project name, so review happens before any mapping:

- `mvtec`: oriented boxes become CVAT rotated rectangles (`rotation = -degrees(phi) mod 360`; a test shows the rectangles have the README's corners for seven angles; a 20-image import preserved every rotation). Full import done: CVAT project 14, 20 tasks, 384 images, 4,427 shapes, every label and rotation equal to the source (checked image by image). **Coordinates checked too (2026-12-22)** with [cvat_verify_coordinates.py](../services/ms02-computer-vision/tools/cvat_verify_coordinates.py), which reads project 14 back through the CVAT API: 384 images, 4,427 of 4,427 shapes matched one-to-one to a source box, label equal, `xtl ytl xbr ybr` within the import's two-decimal precision, rotation equal modulo 360, and the corners computed from CVAT's rectangle plus rotation equal the corners computed independently from the README formula (worst gap 0.0 px over all boxes). 49 corners of rotated boxes lie slightly outside the image: information only, MVTec boxes touch the border. 6 unit tests cover each kind of drift. Tasks of 20 images, because the local CVAT workers time out on large tasks (a 384-image task and a chunked upload both failed with Redis read timeouts).
- `yolo`: a Mendeley or Roboflow YOLO folder, with `data.yaml` rewritten to archive-relative paths, imported as Ultralytics YOLO Detection.

## Statistics (2026-12-22)

[dataset_stats.py](../services/ms02-computer-vision/tools/dataset_stats.py) (2 tests) reports images, groups and boxes per source, partition and class from the same inputs as the bundle builder, and warns about a missing class, a class absent from valid or test, non-webcam images in valid or test, and groups crossing partitions. Current data (MVTec only, official splits, research benchmark, not a project partition):

| source | split | images | Bolt | Nut | Screw | Washer |
|---|---|---|---|---|---|---|
| mvtec | train | 269 | 0 | 982 | 2137 | 0 |
| mvtec | valid | 55 | 0 | 194 | 453 | 0 |
| mvtec | test | 60 | 0 | 202 | 459 | 0 |
| **total** | | 384 | 0 | 1378 | 3049 | 0 |

Warnings: no Bolt, no Washer, and valid and test are not webcam. No other archive has arrived (checked Downloads, the dataset folders and the user profile on 2026-12-22): Mendeley bolts, both Roboflow sets and Zenodo are still to download by hand, so nothing new was qualified, harmonised, compared for duplicates or imported into CVAT.

## Roboflow manual downloads

Links, saved-evidence checklist and the version choice are in [l15c-roboflow-manual-download.md](l15c-roboflow-manual-download.md):

- Fastener Object Detection: <https://universe.roboflow.com/automated-disassembly/fastener-object-detection>
- mechanical fasteners: <https://universe.roboflow.com/capstone-19miv/mechanical-fasteners>

## Merge and independent partitions (prepared, nothing run on training)

1. `merge_sources.py inventory <source> <folder>`, then `plan`: classes, boxes, polygon rows, shortest side, drops; unmapped or `TO_CONFIRM` classes stop it.
2. `dedup_group_split.py analyze --images <staging> --out groups.csv [--provenance webcam.csv]` over all sources together; scraped sets are expected to overlap.
3. `merge_sources.py partition --groups groups.csv --webcam-prefix webcam/ --out assignments.csv`: external images train only, webcam groups split whole, external duplicates of a webcam image dropped and listed.
4. `dedup_group_split.py check --groups groups.csv --assignments assignments.csv --heldout-sha256 <webcam hashes>` must report ok.

A branch containing MVTec is non-commercial throughout.
