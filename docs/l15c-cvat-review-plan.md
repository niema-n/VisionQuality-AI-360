# L15C CVAT Community review plan

## Local feasibility decision

CVAT Community is self-hosted and officially deployed with Docker Compose. The current upstream latest release checked on 2026-12-21 is `v2.86.0`; pin that release if the local deployment is retried. CVAT's [official installation guide](https://docs.cvat.ai/docs/administration/community/basics/installation/) documents Windows through WSL2 and Docker Compose, but does not publish a minimum RAM figure.

This host has 31.6 GiB physical RAM and 116.6 GiB free on C:, but only about 5.8 GiB RAM was free during this checkpoint. Forty-seven containers were running, including two Anomalib Studio instances using about 4.9 GiB combined. The Docker environment already contains 68 images (32.2 GB) and 42 volumes (9.0 GB). CVAT's full Compose stack would add its server, worker, database, Redis, ClickHouse, OPA, and supporting services. Because free memory is below the operational headroom needed to qualify another multi-service stack while preserving all current services, **installation and startup are NO-GO on this live host checkpoint**. No CVAT images were pulled, no containers/networks were created, and no existing service was stopped.

## Review project layout to use when resources permit

Use a loopback-only, isolated CVAT Community project at a pinned release. Keep this project and the webcam-capture project separate. Import is for local review only; it is not a licence or provenance decision and must not turn any blank annotation into a confirmed negative.

1. **`ARG_FIXINGS_3_v4 — empty-label adjudication`**: the 62 images with empty label files. Reviewers assign an image-level decision: confirmed background, missing objects (draw boxes), or uncertain. Preserve reviewer and rationale. Until signed off, all rows remain pending.
2. **`ARG_FIXINGS_3_v4 — near-duplicate groups`**: all images from the 20 candidate pair edges, with the pair/group manifest alongside the task. Reviewers confirm same/different capture or physical-part group. Do not split a confirmed group across train/validation/test.
3. **`ARG_FIXINGS_3_v4 — polygon-derived box review`**: images containing the 2,070 source polygons, preloaded with their verified axis-aligned boxes. Review object coverage and class for each candidate; preserve the source polygon and box conversion audit outside the exported annotation result.
4. **`VisionQuality webcam — independent capture set`**: a distinct project using the approved four-class taxonomy. Record part/lot, session, camera settings, and reviewer IDs. Keep each physical part, burst, and capture session in one partition group. Include empty controls, clutter, occlusion, and material variation without sharing source files or project tasks with ARG_FIXINGS_3.

Import YOLO annotations using CVAT's [Ultralytics YOLO Detection](https://docs.cvat.ai/docs/dataset_management/formats/format-yolo-ultralytics/) format. After a reviewer completes a small sample, export that sample in the same format and verify class order, normalized box coordinates, image-label filename matching, and round-trip boxes. CVAT supports YOLO Detection boxes and the Roboflow-style `train/images` and `train/labels` folder order. Export success is a format check, not human qualification.

Use existing review material from `evidence/ms02-l15c/arg-fixings-v4-human-review/`: the 62-row empty-label queue, 2,070-row polygon/box queue, 20-row pair queue, and the contact sheets. No human validation has been entered by this checkpoint.

## Deployment re-entry criteria

- Free memory is sufficient for CVAT's complete Compose stack while all current business services and Studio remain healthy; measure with the actual pinned stack before importing data.
- Pin the `v2.86.0` upstream source/Compose and image digests; bind the UI to loopback and use new CVAT-only storage.
- Keep Roboflow content local until source rights are resolved; do not upload it to a hosted CVAT service.
- Back up the project configuration and review exports locally. Keep signed human decisions, source archive hashes, and group metadata outside CVAT's lossy YOLO format.

## Update 2026-12-21: local deployment GO (Lots A and C)

The earlier NO-GO was a memory-headroom decision. After stopping the superseded l09–l14 QA stacks and the `vq360-frontend-*` QA frontend (19 containers, stopped not removed, about 1.75 GiB of Docker VM memory recovered; the isolated l15b/l15c stack, primary services and all volumes untouched), CVAT Community `v2.86.0` was deployed. Full detail, URL and reviewer instructions: [l15c-cvat-local-deployment.md](l15c-cvat-local-deployment.md). The 62-label and near-duplicate tasks exist; the polygon-box and webcam projects are still to be created. No human decision has been entered.
