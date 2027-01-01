# L15C.1: webcam simulation, guided capture and pre-annotation (2026-12-22)

No physical part is available yet. This page records what was built and **measured** without one, and what stays pending. **Nothing here is a physical capture, a human validation or a qualification result.** The independent webcam set, its pilot (CVAT project 15) and the real webcam qualification stay pending; nothing of it blocks the preparation of L15C.2 on Colab.

**Closed on 2026-12-22 as a technical GO** (streaming path, authentication, latency and rate measured; no detection claim). The physical collection stays pending. The data separation is re-checked in [l15c2-exploratory-runbook.md](l15c2-exploratory-runbook.md).

## GO / NO-GO

| Item | Decision | Basis |
|---|---|---|
| Relevance index of local images | GO | built over the 4 new sources, MVTec and ARG, quarantines and decisions respected |
| Simulation of the webcam flow (portal, WebSocket, MS02) | **GO** as a technical test | 162 frames analysed in the real browser against the real MS02, 0 errors |
| Simulation as evidence for the qualification | **NO-GO**, by construction | SIM- images are copies of training-source images |
| Guided capture page | GO to try with a camera; **not yet used on a physical part** | 14 unit tests; Chrome with its fake camera saved 3 automatic captures at 1920 x 1080 |
| Classical pre-annotation, plain-background single parts | **GO** as proposals for a human to correct | 89 % at IoU >= 0.5 on 200 images of the closest proxy |
| Classical pre-annotation, clutter or several parts | **NO-GO** | 55 % at IoU >= 0.5 on cluttered scenes |
| Grounding DINO | **not reused** | see below |
| Physical pilot (40 parts) and final capture | PENDING | needs the parts, consent and two reviewers |
| L15C.2 exploratory Colab | prepared, **not authorised** | unchanged conditions, see [l15c-exploratory-training.md](l15c-exploratory-training.md) |

## 1. Relevant images (T1)

[relevance_index.py](../services/ms02-computer-vision/tools/relevance_index.py) (3 tests) lists every harmonised image with its source, status (`usable`, `quarantined`, `blocked_source`), reason, classes, boxes, group and size, and writes `relevance_summary.json`. A NO-GO or HOLD source is listed so that it is visible but is never selectable; quarantined images keep their reason. Images that contain the class:

| Class | Usable images | of which one object | By source | In blocked sources (not usable) |
|---|---|---|---|---|
| Bolt | 1,115 | 754 | Mendeley 768, mechanical fasteners 347 | 172 |
| Nut | 1,057 | 702 | mechanical fasteners 702, MVTec 355 | 496 |
| Screw | 1,202 | 818 | mechanical fasteners 818, MVTec 384 | 246 |
| Washer | 286 | 286 | mechanical fasteners 286 | 146 |

The MVTec AD folders `bottle`, `metal_nut` and `screw` (anomaly detection, 355 / 428 / 599 files with masks) are only counted, never read as detection data and never modified.

## 2. Simulation of the webcam flow (T4)

- **Pack**: [simulation_pack.py](../services/ms02-computer-vision/tools/simulation_pack.py) (3 tests) takes 10 images per class, **40 in all**, from usable rows of GO, GO conditional and GO academic sources only, pure scenes (every box of one class), one per pixel group, round-robin over the sources: Bolt 5 Mendeley + 5 mechanical fasteners, Nut 10 mechanical fasteners, Screw 5 MVTec + 5 mechanical fasteners, Washer 10 mechanical fasteners. Files `SIM-001...` with `simulation_pack.json` (`"simulation": true`, expected class, origin and SHA-256 of each image, `not_for` list). The `SIM-` prefix is treated like the pilot prefix by the webcam tools (excluded from every bundle, rejected by `validate --plan`).
- **Portal**: the *Inspection en direct* page has a third source, **Simulation (images locales)**, next to Webcam and Vidéo locale. It reads a pack, refuses a manifest that does not declare `simulation: true`, draws the images on a canvas and feeds them as a video stream into the **existing** sampler, WebSocket and MS02: nothing in the backend or the gateway changed. The mode is explicit: an amber **SIMULATION** banner ("aucune capture physique. Ne pas utiliser pour la qualification webcam"), a SIMULATION badge on the source panel, the mode line `SIMULATION · 40 images locales · 5 images/s` and the expected class of the current image under the preview. 4 Node unit tests, `tsc` clean, 15 of 15 Node tests green.
- **Measured** in Chrome against the isolated MS02 (`simulation_browser.py`, 160 frames requested, authenticated as the isolated admin): 

| Run | Frames analysed | FPS analysed | Round trip p50 / p95 / max | Errors | Distinct images analysed |
|---|---|---|---|---|---|
| first | 32 | 2.43 | 127 / 582 / 633 ms | 0 | 26 of 40 |
| full | 162 | 2.59 | 102 / 310 / 482 ms | 0 | 40 of 40 |

  The portal shows 2.56 analysed FPS and a p95 of 289 ms, consistent with the script's own timing. The FPS is capped by the portal's sampler (one frame in flight, interval of at least 200 ms), not by the simulated source: asking for 15 images/s would not raise it. MS02 answered `unknown` to all 162 frames: it holds three frozen anomaly products (bottle, metal nut, screw) and **no fastener detector**, so this test proves the streaming path, authentication, latency and rate, not detection. A non-simulation manifest was refused with the message "pack refusé".
- **How the harness runs**: the running portal image was not touched. [vite.simulation.config.ts](../services/visionquality-frontend/vite.simulation.config.ts) serves the current sources and forwards the API and WebSocket paths to the isolated gateway. To put the button in the portal itself, rebuild the portal image with the existing `start-qa.ps1`.

## 3. Guided capture page (T2)

[webcam_capture_server.py](../services/ms02-computer-vision/tools/webcam_capture_server.py) and its page serve `http://127.0.0.1:<port>/?t=<token>` (local only, one-time token, local-origin check). It reuses `webcam_collection` for everything else.

- **Guided shots**: for each part of the session, 4 angles (top, side, 45 degrees, head close-up); then the scene shots (several parts, clutter, occlusion, empty background) in the numbers the manifest rules need, computed by the server (`required_scenes`): a session of 12 parts and 4 angles passes `validate --plan` in the test.
- **Automatic capture**: the page measures sharpness (variance of the Laplacian), mean brightness, saturated or black share, motion and a 64-bit difference hash. It shoots when all gates pass, the picture has been steady for about a second and the part has moved since the previous shot, so a pose is never shot twice. The space bar shoots by hand, still behind the gates.
- **Control before saving** (server): JPEG, shortest side at least 720 px, blur, brightness, saturation, byte-identical file, near duplicate (hash within 4 of an earlier shot of the same part and scene), part in the session, scene known, and a camera that calls itself `fake` is refused (only `--allow-fake-device` for tests), so no simulated frame can enter the capture set.
- **Automatic identifiers and manifest**: file `PART_shot_NN.jpg`; `part_id`, `scene_type` and `classes_present` from the guided step and the plan; SHA-256, resolution, UTC time and bursts from `init_manifest`; `manifests/<session>.csv` rewritten after every accepted shot; `capture_events.jsonl` keeps the measurements and the camera settings.
- **Tested for real**: 14 unit tests (each refusal, HTTP token and origin, a complete session that validates) and `capture_browser.py`, which drives the page in Chrome with its fake camera in a temporary folder deleted afterwards: 3 automatic captures at 1920 x 1080, manifest rows, SHA-256 equal to the files, next instruction advanced. **Not tried with a physical camera.** The server trusts the blur, brightness and hash sent by the page (it re-checks them against the thresholds but cannot decode the JPEG with the standard library): `webcam_collection.py quality` is the place to add a Pillow re-measurement if a session ever looks odd; the thresholds (blur 60, brightness 50 to 205) are starting values to calibrate on the first real session, and the URL accepts `blur`, `lo`, `hi`, `clip`, `still`, `move`, `stable` to change them.

## 4. Pre-annotation (T3)

**Method**: [autobox.py](../services/ms02-computer-vision/tools/autobox.py) (5 tests): estimate the lighting with a heavy blur, threshold the difference, erase regions that touch the border (paper edge, rotation corners), keep the best area x centrality region, tighten against the ring around it. No model, no download, about 1.2 s per image in pure Python (Pillow only to read the image). The class is never guessed: it comes from the part sheet.

**Measured** against human-labelled single-part boxes:

| Set | Images | Proposed | Median IoU | IoU >= 0.5 | IoU >= 0.75 | IoU >= 0.9 |
|---|---|---|---|---|---|---|
| mechanical fasteners (one part on white paper, the proxy of the pilot) | 200 | 198 | 0.78 | **89 %** | 58 % | 9.5 % |
| of which Washer / Nut / Screw / Bolt (median IoU) | | | 0.83 / 0.79 / 0.76 / 0.74 | | | |
| simulation pack, single-box images | 34 | 39 of 40 | 0.77 | 88 % | 62 % | |
| Mendeley (cluttered scenes, 40 single-bolt images) | 40 | 39 | 0.51 | 55 % | 20 % | 5 % |

Reading: on a plain background the proposal is a good starting box (usually off by a few pixels, rarely a miss); on a cluttered scene it is not. The method is therefore used **only for shots of a single part on the matte background**; the multi, clutter and occlusion shots get no proposal and are drawn by the reviewers.

**Grounding DINO**: not reused. Its recorded gate failed (about 6 % precision, 2 of 297 at IoU >= 0.5, on small dense objects, [l15c-autolabel-gate.md](l15c-autolabel-gate.md)) and no measurement here argues for it: the classical method already reaches 89 % in the regime where one part fills the frame. Re-entry only if the real pilot shows the classical proposals failing (the `compare` step below measures it), and then with a new measured comparison, not the old verdict.

**CVAT**: [cvat_webcam_setup.py](../services/ms02-computer-vision/tools/cvat_webcam_setup.py) gained `--simulation PACK`, `--proposals CSV` and `--compare-task ID`. Boxes are imported with source `auto` (reviewers can filter on it), the class from the part sheet, `part_id` filled and `review = drawn`. Done now: project **21** "SIMULATION technical pilot - authorised local images, NOT webcam, never training or evaluation" (guide opens with the simulation notice), task **129**, 40 images and 39 preloaded proposals. `--compare-task` reads the task back and counts how many proposals the reviewers left unchanged, adjusted, redrew or rejected, and the boxes they added: that is the measured time saving, and the check that DINO is not needed. Before any review it reports 39 of 39 unchanged, which only shows the round trip works. No human has reviewed project 21.

For the real pilot, the same options apply to project 15: `cvat_webcam_setup.py --pilot --images captures/S --manifest manifests/S.csv --task PILOT-S --proposals proposals.csv`; only validated captures enter CVAT (the existing gate).

## 5. Simple procedure

**A. Test the simulation (no part needed)**
1. Isolated stack up: `python services/visionquality-frontend/deploy/l15c_stack.py check`.
2. `bash services/visionquality-frontend/tests/simulation_qa.sh 160 5` starts the harness, runs the browser test, prints latency, FPS and coverage, and stops the harness. For a manual look, start the harness (same script, or the `docker run` line inside it), open `http://127.0.0.1:5173/`, sign in, *Inspection en direct*, **Simulation (images locales)**, select all files of `datasets/external/_simulation/pack`.
3. Rebuild the pack when the data change: `relevance_index.py ...` then `simulation_pack.py --index datasets/external/_relevance/relevance_index.csv --out datasets/external/_simulation/pack`.

**B. Rehearse the review (no part needed)**: open http://localhost:8088/projects/21, task 129, correct the proposals (source `auto`), then `cvat_webcam_setup.py --password-file <file> --compare-task 129 --proposals datasets/external/_simulation/proposals.csv`.

**C. When the 40 parts exist** (nothing below has been run on a physical part)
1. `webcam_collection.py plan --pilot --out pilot_plan.csv`, then `pilot-kit` (part sheet, log, folders), as in [l15c-webcam-capture-protocol.md](l15c-webcam-capture-protocol.md).
2. Per session: `python services/ms02-computer-vision/tools/webcam_capture_server.py --plan pilot_plan.csv --session PILOT-S01 --captures captures --manifests manifests --operator <initials> --camera-id <camera> --lighting "diffuse 5000K" --background "matte grey" --consent-ref <ref>`; open the printed address, **Démarrer la caméra**, follow the instructions; lock focus and exposure in the camera's own application first if it has one.
3. `webcam_collection.py validate --manifest manifests/PILOT-S01.csv --images captures/PILOT-S01 --plan pilot_plan.csv`.
4. `autobox.py propose --images captures/PILOT-S01 --out proposals.csv`, then `cvat_webcam_setup.py --pilot ... --proposals proposals.csv`; two reviewers; `--compare-task`; `pilot-report`.

## 6. L15C.2 on Colab, not blocked

The exploratory notebook, bundle and receipt draft exist and need only the signatures listed in [l15c-exploratory-training.md](l15c-exploratory-training.md). The simulation lifts none of the qualification conditions: the Washer figure stays a smoke test, valid stays external, the webcam valid and test sets do not exist, and the pack, being made of copies of training-source images, can never be evidence. Physical collection is postponed, not replaced.
