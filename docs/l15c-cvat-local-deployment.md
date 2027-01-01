# L15C CVAT local deployment and review tasks

Written for the human reviewers of ARG_FIXINGS_3 v4. Nothing here is a validation: the boxes preloaded in CVAT are the machine-derived boxes from the review candidate, not human-approved annotations.

## Access

- UI: <http://localhost:8088> (loopback only, bound to `127.0.0.1`). Project: <http://localhost:8088/projects/5>.
- Account `vq-reviewer` (superuser). The password is in `<cvat-clone>\.vq-state\vq-reviewer-password`, outside the repository. Create one account per reviewer in the Django admin (`/admin`) before real sign-off so reviewer IDs are individual.
- CVAT Community `v2.86.0` (upstream commit `ee5330af`), source clone `<cvat-clone>`, override [docker-compose.vq360.yml](../services/ms02-computer-vision/tools/cvat/docker-compose.vq360.yml): loopback port 8088, subnet `10.239.44.0/24`, Grafana and the webhook/quality-report/consensus workers disabled. Image digests: `cvat/server` `sha256:6878b609…927b15`, `cvat/ui` `sha256:8a632908…4391e1`. Own volumes `cvat_*`; no data shared with VisionQuality services.
- Start/stop: `docker compose -f docker-compose.yml -f docker-compose.vq360.yml up -d` / `stop` in the clone, with `CVAT_VERSION=v2.86.0`. Cost measured when idle after import: about 3.0 GiB (14 containers).

## What was imported

Source for images and boxes: `evidence/ms02-l15c/colab-candidate/fasteners-yolo` (274 images, 5,557 derived boxes, 62 empty label files; image bytes verified identical to the immutable source archive). The raw `datasets/arg_fixings_3_v4_yolo26` labels cannot be imported as-is because 2,070 rows are polygons, which the Ultralytics Detection importer rejects.

| Task | Images | Preloaded boxes | Purpose |
|---|---|---|---|
| 13 `train` / 14 `val` / 15 `test` | 182 / 47 / 45 | 3,563 / 901 / 1,093 (total 5,557) | Full dataset, original splits |
| 18 `EMPTY LABELS - adjudication (62)` | 62 | 0 | Decide each blank image |
| 19 `NEAR DUPLICATES - group review` | 23 | 284 | Images of the 20 candidate pairs |

## Export test

All three split tasks exported with *Ultralytics YOLO Detection 1.0* and compared with the source label files: 274 files, 5,557 boxes, no class or coordinate difference above 2e-4, class order `0 Bolt, 1 Nut, 2 Screw, 3 Washer` preserved. CVAT writes a `data.yaml` with `train: train.txt` and omits label files for images with no box. This proves the format round trip only.

## Human validation instructions

1. **Empty labels (task 18).** For every image decide `true_negative` (no fastener visible anywhere, leave empty), `unannotated_object` (draw a rectangle per visible Bolt/Nut/Screw/Washer) or `uncertain`. Zoom in; small fasteners on tables and bins were seen in the contact sheets. Never assume a background-looking image is negative.
2. **Near duplicates (task 19).** Compare the pairs listed in `near-duplicate-review.csv` and set `relationship` and `shared_group_id` (same physical part/capture session means same group). Correct boxes only if they are wrong.
3. **Record decisions outside CVAT.** CVAT's YOLO export is lossy: write verdict, corrected boxes, group, reviewer ID and notes in `evidence/ms02-l15c/arg-fixings-v4-human-review/*.csv`. After review, export the task (*Actions → Export dataset → Ultralytics YOLO Detection 1.0*) and keep the archive with its SHA-256.
4. Mark a job *completed* only after the row is signed. Any `uncertain` row keeps training blocked. Rights/licence HOLD and the YOLO pilot NO-GO are unchanged.

## Not done yet

The 2,070-polygon box review project and the independent webcam project in the plan are not created. The importer is [cvat_review_import.py](../services/ms02-computer-vision/tools/cvat_review_import.py) (`--project 5` reuses this project).

Update: grouped review tasks and the automatic pre-annotation pilot (failed gate) are in project 7; see [l15c-autolabel-gate.md](l15c-autolabel-gate.md).
