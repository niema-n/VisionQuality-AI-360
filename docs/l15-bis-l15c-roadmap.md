# Roadmap consolidée · L15 bis et L15C

Checkpoint: resumed at `5d03c18e`; local closeout follows the preserved L15 bis receipts. The QA instance currently exposes healthy MS01–MS07 containers and has existing L15 bis browser and physical-camera receipts. The principal MS07 instance and frozen models/data releases remain outside this work.

## L15 bis · closeout

| Work | State | Evidence / remaining condition |
| --- | --- | --- |
| Fresh identity and portal bootstrap | Partial GO | A new isolated bootstrap completed with fresh MS07, MS06, portal and TLS gateway and passed health checks. It does not start the seven-service business stack. The existing QA stack has healthy MS01–MS07. A fully fresh MS01–MS07 stack is NO-GO until an isolated, pinned bundle for frozen artifacts, datasets, service identities and storage is qualified. |
| Docker secrets and HTTPS | GO | Bootstrap uses read-only Docker secret mounts, localhost-only published ports, local TLS SANs and an ACL limited to the current account, SYSTEM and Windows Administrators. Fresh MS07, MS06 and HTTPS health checks returned 200. |
| Webcam optimization and measurements | Partial GO | Capture request capped at 640×360, sample interval 200 ms, one frame in flight; UI reports FPS and latest/p95 round-trip latency. Physical measurement improved from 1.35 to 4.16 FPS; new RTT is 12 ms latest / 54 ms p95. Camera frame brightness remains 8/255, so camera image quality is NO-GO pending lighting/cover check. |
| Targeted regression | Partial GO | Existing QA receipt covers session rotation, reactivation, RBAC, password change, MS06 cancellation, JPEG import, MS02/01/04/05 and simulated video. New frontend tests (11), container build/typecheck, converter tests (4), Ruff, Compose parse and bootstrap syntax all pass. |
| Consolidated roadmap | GO | This file is the versioned status and gate record. |
| Local commit | Pending | Preserve the earlier receipt commits; this checkpoint records only new L15C/bootstrap work. |

## L15C · YOLO preparation

### Follow-up from 5d03c18e (2026-12-21)

- ARG_FIXINGS_3 exact v4 was checked at its versioned Roboflow page: 274 images, published 182/47/45 split, and page-level CC BY 4.0. An unauthenticated request to its exact v4 YOLO26 export returned HTTP 403. No image files were downloaded; class map, boxes, image integrity, duplicates, balance, complete labeling and group leakage remain unverified. Dataset-level SHA-256 manifest is therefore not materialized. Decision stays scientific/legal **NO-GO**; details are in `evidence/ms02-l15c/arg-fixings-3-v4-access-audit.json`.
- The existing converter suite was rerun once for this requested checkpoint: 4 passed.
- Full fresh MS01-MS05 + Studio bootstrap remains **NO-GO** pending an isolated technical-identity plan, pinned artifact/data manifest and Studio deployment definition. Existing QA services/volumes were not used or touched; the already qualified four-service fresh bootstrap remains healthy. See `evidence/ms00-l15/bootstrap-full-stack-checkpoint.json`.
- Webcam measurement with an illuminated identifiable part is pending workstation setup; previous receipt remains the only physical measurement and does not validate quality.

| Work | State | Gate |
| --- | --- | --- |
| Four-class taxonomy | Prepared | `screw`, `nut`, `bolt`, `washer`; see the annotation rules below. |
| Dataset and licence qualification | NO-GO | Exact manual v4 export is present and audited; 62 empty labels include visually apparent unannotated objects, asset/source provenance is absent, and 20 cross-split near-duplicate pairs are candidates. See `evidence/ms02-l15c/qualification.md`. |
| YOLO conversion and leakage checks | Prepared, audit complete | 274 images, 5,557 box instances after axis-aligned conversion of polygon rows; 0 exact byte duplicates. Physical-part/session independence is not verifiable. Audit and SHA evidence are in ignored local `evidence/ms02-l15c/arg-fixings-v4-review/`. |
| CPU model choice | NO-GO pending license | YOLO26n is the provisional technical candidate; YOLO11n and YOLOv8n are compatibility comparators. All Ultralytics models need the AGPL route or enterprise terms for a private MS02 deployment. YOLOX-Tiny is a permissive-code fallback, but the official checkpoint license needs written clarification. |
| Colab package and metrics | Prepared, gated | Notebook and 86.7 MB review-only package are locally prepared. Package is NO-GO and must not be uploaded/run; no training has run. |
| Physical collection | Prepared | Use the protocol below if external datasets stay blocked. |
| Isolated identities and artifacts | Partial GO | Eight least-privilege identities verified; isolated copies of MS04 tracking/artifact/registry volumes have manifests. Primary MS07 and source volumes were read-only/untouched. Fresh Studio overlay resolves only loopback port 8300 and isolated data/log mounts; full MS01–MS05 bootstrap remains NO-GO until all compose networks and artifact mounts are integrated and healthchecked. |
| Local commit | Pending | Commit dataset and bootstrap records separately. |

## Annotation taxonomy and collection protocol

Use one object box and exactly one catalogue class per visible instance. Boxes are pixel-coordinate half-open `[xmin, ymin, xmax, ymax]` in the original image; annotation review confirms all four sides include the visible instance and do not include a neighbouring object. Keep occluded/truncated state as separate metadata if the source format supports it. Do not label a defect type: this detector identifies fastener family only.

- `screw`: externally threaded fastener with a drive head, including pointed and blunt screws.
- `bolt`: externally threaded fastener with a head and shank, typically paired with a separate nut. The catalogue owner must approve edge cases before annotation begins.
- `nut`: internally threaded fastener, including hex and wing nuts.
- `washer`: unthreaded annular disk, including flat washers. Exclude lock washers until a class decision is approved.
- Exclude studs, threaded inserts, rivets, nails, loose fragments, and objects whose family is visually ambiguous. Record exclusions; do not force them into one of the four classes. Annotate empty/background images with a background row and no box.

For new physical data, obtain a documented site/worker consent and confirm the business has rights to the captured images. Capture on real target parts and operating stations over varied lots, operators, views, distances and normal lighting; include clutter, partial occlusion, empty frames and realistic backgrounds. Never place frames from one video, burst, physical part or near-duplicate set into different partitions. Record part/lot, station, date, camera, sequence and annotation-review IDs in metadata; remove faces, screens, labels, credentials and unrelated sensitive content before retention.

Collect a pilot from at least five independent lots per class so three lots can be assigned to train, one to validation and one untouched for test. Keep entire lots and part/acquisition groups together. Determine object counts by a prespecified confidence-interval target with the process owner before the confirmatory collection; do not infer a sufficient sample size from the convenient pilot. Have two reviewers independently check every test box, resolve disagreements before split lock, and compute exact and near-duplicate reports before any model selection. Fit only on train, select settings and operating points on validation, and open test once after lock.

## Dataset leads already reviewed

- Existing MS03 Gold MVTec AD Screw/Metal Nut remains usable for its qualified historical role, not as four-class reviewed box training data.
- Official MVTec Screws is real and has oriented boxes for screw/nut variants, but excludes commercial use and lacks washers. It is not eligible for closed MS02 use without written permission.
- Roboflow ARG_FIXINGS_3 advertises the four families and CC BY 4.0, but its exact downloadable version, asset sources, complete annotations, duplicate groups and rights scope are unresolved. Hold pending a pinned export and source-level evidence.
- Industry Dataset for MDL lists all four families but mixes self-captured and internet images; the repository README also says its category folders are not uploaded. The repository MIT notice alone does not establish asset-level rights. NO-GO.
- The Hugging Face fasteners sample is synthetic and CC BY-NC-SA 4.0. It may be research-only synthetic pretraining after separate approval, never the required real test cohort.
- Ultralytics YOLO27 is only a preview; its weights and package support are unavailable. Keep it out of this candidate set until release and license terms.

## Closeout decisions

L15 bis can close only after fresh-start scope is stated as either the four-service identity portal or all seven business services, secret ACL/HTTPS checks pass, and the webcam improvement receipt is recorded. If camera brightness remains under 8/255, record the stream transport as working and keep camera image quality NO-GO until lighting/cover is checked. Do not weaken this gate to make the test green.

L15C remains NO-GO for fine-tuning. Dataset licensing and completeness are independent prerequisites; the physical export still has source-rights and annotation-completeness blockers. A prepared notebook or synthetic data does not satisfy them. No L16 work is included.

## L15C follow-up checkpoint · 2026-12-21 · resumed from 91c26ff9

This checkpoint supersedes the earlier dataset-access and bootstrap status entries above where the manually downloaded v4 archive and isolated stack are now available. The original archive was preserved unchanged (SHA-256 `53d62d2931a09adadcf0bb93e13d959a7c8d270df0126f6c9dc40ee8d8342887`). All 274 images and four classes were inspected by the existing qualification report; box conversion is verified for 3,487 source boxes and 2,070 polygons (5,557 exact matches). Human review remains pending for 62 empty labels, polygon coverage, and 20 near-duplicate pairs. Provenance and rights chain remain insufficient despite the page-level CC BY 4.0 label. Dataset correction, Colab training package release, and fine-tuning therefore remain **NO-GO**.

Bootstrap status: isolated MS01–MS05, Studio, MS07/portal/TLS gateway and restored MS04 artifacts are healthy. Eight isolated service identities were verified. A scoped MS01 service JWT was also accepted by MS02 over CA-verified HTTPS using a synthetic 1×1 image smoke request. MS06 is not ready because its configured Ollama endpoint refuses connections. Overall seven-service bootstrap remains **NO-GO** until that dependency is available. The primary MS07 and active volumes were preserved; no Docker networks were removed.

Targeted verification: Ruff passed for the changed Python tools using the existing offline development image; no PyTorch was installed. The existing dataset-converter tests passed (4/4), seven changed scripts compiled, and the source-to-derived box comparison reported 5,557/5,557 matches. Evidence and human review artifacts remain local/ignored. See `l15c-dataset-remediation.md` and `l15c-bootstrap-closeout.md` for details. No training or L16 work was started.

## L15C follow-up checkpoint · 2026-12-21 · resumed from e8055d4d

- **Lot A — NO-GO:** the isolated MS06 container cannot open TCP to `host.docker.internal:11434`; `/health/ready` returns 503. Windows has no running/installed Ollama process/service/command and the local model directory is empty. The L13 Qwen3-VL 2B digest is recorded historically, not present locally. No model was pulled and no real assistant consultation was claimed. See `l15c-ms06-bootstrap-gate.md`.
- **Lot B — deployment NO-GO on the current live host:** C: has 116.6 GiB free, but Windows had about 5.8 GiB RAM free while 47 containers were active; both Studio instances use about 4.9 GiB together. CVAT Community startup and data import were deferred to preserve active services. The pinned-release review plan defines empty-label, pair-group, polygon-box, and separate webcam projects; no human decisions were entered. See `l15c-cvat-review-plan.md`.
- **Lot C — preparation only:** the 13-cell YOLO26n Colab notebook parses and contains no executed outputs. Its qualification/licence, package digest, GPU and held-test gates were checked. Entry criteria and stop conditions are recorded; data rights and human qualification still block the pilot. No upload or training occurred. See `l15c-yolo-pilot-gate.md`.

No previous dataset audit was repeated; active service stacks, MS07 principal, frozen models and volumes were left untouched. No L16 work was started.
