# Webcam capture protocol: from the portal to CVAT

For whoever captures the independent real-image set. Rules that decide whether the images can be used are in [l15c-dataset-remediation.md](l15c-dataset-remediation.md); source and split policy in [l15c-real-dataset-strategy.md](l15c-real-dataset-strategy.md). Confirm site and worker consent first.

## What the portal can and cannot do

The portal's "Inspection en direct" webcam page is for framing and quick checks of light and focus: it sends frames to MS02 for analysis, downsizes them to at most 640 px wide (the live setting) and keeps nothing. Its frames are therefore **not** dataset images. Capture the stills with the camera's own application at full resolution.

## Plan the parts before capturing (leakage-free by construction)

`python services/ms02-computer-vision/tools/webcam_collection.py plan --out capture_plan.csv` assigns **physical parts** to train, valid and test and groups them into sessions that each contain parts of one split only (default 150 parts per class: 75 / 30 / 45, 600 parts, 50 sessions, fixed seed). Write each `part_id` on a part sheet and capture a part only in a session of its planned split. `validate --plan capture_plan.csv` later reports any capture that leaves the plan (part in the wrong session, unknown part or session).

Why these sizes: views of one part are correlated, so the number of independent parts is what limits a claim. With a true recall of 0.9, the 95 % Wilson interval is [0.70, 0.97] for 20 parts, [0.74, 0.97] for 30, [0.79, 0.96] for 50, [0.81, 0.95] for 70 and [0.83, 0.94] for 100. 45 test parts per class gives about plus or minus 0.10, 30 validation parts per class is enough to choose a threshold, and the plan is the proposal to sign or change before capture starts. Identical-looking items of one type are still treated as separate parts only if they are physically separate and sit in different sessions.

## Pilot first: 10 physical parts per class

Before the 600-part capture, rehearse the whole chain on **40 parts** (10 Bolt, 10 Nut, 10 Screw, 10 Washer). The pilot checks the process, not the model: it is not the final qualification and cannot become part of it.

- Plan: `webcam_collection.py plan --pilot --out pilot_plan.csv` (parts `PILOT-<CLASS>-NN`, sessions `PILOT-Sxx`, split `pilot`, fixed seed; the plan used on 2026-12-22 is `evidence/ms02-l15c/sources/pilot_plan.csv`). Its part and session names exist in no other plan, so `validate --plan <final plan>` rejects a pilot capture and `validate --plan pilot_plan.csv` rejects a final one, and also reports pilot parts not yet captured.
- CVAT: a separate project, "VisionQuality webcam - PILOT" (id 15, guide attached): `cvat_webcam_setup.py --pilot ...`.
- Exclusion: `webcam_collection.py pilot-exclude --manifest <pilot manifest> --out pilot_quarantine.csv`, then `assemble_yolo.py --quarantine webcam=pilot_quarantine.csv` refuses any pilot image. A pilot part may not be photographed again for the final set, and the pilot images never serve for validation or test.
- Kit: `webcam_collection.py pilot-kit --plan pilot_plan.csv --out pilot-kit` writes the printable part sheet (`part_sheet.md`, `part_sheet.csv`: ID, class, session, and blank columns for type and size, finish, head or drive so the 10 parts per class can be chosen to differ), the capture log with the time and dispute fields, one folder per session under `captures/`, and the exact `init`, `validate` and CVAT commands of each session. Pick the 10 parts of each class to vary in size, finish and head type; for Bolt and Screw apply the decision list when you choose them, and write the type on the sheet. After the sessions, `pilot-report --plan pilot_plan.csv --manifest <each session> --log capture_log.csv` computes coverage, images per part, scene mix, minutes per part and disputes, and exits 0 only when every planned part is captured and the log is complete.
- Same steps and validator as below, same consent. With 10 parts per class the intervals are wide (half-width about 0.2 at recall 0.9): the pilot makes no performance claim.
- **Exit criteria**, recorded before moving on: every planned part captured and validated; 100 % of images pass `validate`; two reviewers annotate every image in CVAT and their disagreement rate and the dispute causes are written down (a bolt or screw dispute means the decision list needs a cue); time per part for capture and for annotation measured, to size the 600-part effort; resolution, exposure, glare and scale-target problems listed with the fix; the manifest to `groups` to `assign` to `assemble_yolo.py` chain run once on the pilot data (without training).

## Guided capture and pre-annotation (prepared, not yet used on a physical part)

`webcam_capture_server.py` (a local page that guides the angles, checks sharpness, brightness and duplicates, and writes the manifest) replaces steps 2 and 3 below; `autobox.py` proposes boxes for single-part shots and `cvat_webcam_setup.py --proposals` preloads them in CVAT. Commands, tests and limits are in [l15c-simulation-pilot.md](l15c-simulation-pilot.md). Until parts exist, the portal's Simulation mode and CVAT project 21 rehearse the chain on authorised local images; they are not captures.

## Steps (one session = one folder)

1. **Set up once per session.** Fixed mount, matte neutral background, diffuse light, scale target in view but outside any part. Lock focus, exposure and white balance; note them. Open the portal live page only to check framing, sharpness and glare, then close it.
2. **Capture** at the camera's native resolution (at least 1280 x 720, shortest side 720 px or more), JPEG or PNG, into `captures/<session_id>/`. Several views per part; keep one part per shot sequence. Include about 10 % empty backgrounds and at least 40 % multi-part, cluttered or partly hidden scenes. Never rename or edit a file after capture.
3. **Pre-fill the manifest** (measures hash, resolution, time and bursts, never typed by hand):
   `python services/ms02-computer-vision/tools/webcam_collection.py init --images captures/S1 --out S1.csv --session-id S1 --lot-id LOT1 --operator <initials> --camera-id <camera> --lighting "diffuse 5000K" --background "matte grey" --consent-ref <ref> --exposure-ms 10 --white-balance-k 5000`
4. **Complete `S1.csv`:** `part_id` (the ID written on the part sheet), `scene_type` (single, multi, clutter, occlusion, empty), `classes_present`. One physical part keeps one `part_id` in every session.
5. **Validate:** `python ... webcam_collection.py validate --manifest S1.csv --images captures/S1`. Fix every reported problem: it checks files, hashes, duplicates, resolution, required fields and the scene mix.
6. **Send to CVAT** (project 8, annotation guide attached): `python ... cvat_webcam_setup.py --password-file <file> --images captures/S1 --manifest S1.csv --task WC-<date>-S1-LOT1`. It refuses images whose manifest does not validate, so unvalidated captures cannot enter CVAT.
7. **Annotate and review in CVAT:** draw the boxes, set `review` to drawn, then reviewer 1 and reviewer 2 as agreed; disputes go to a third person. Export in Ultralytics YOLO Detection format and record the archive SHA-256 together with the manifest; CVAT's export drops provenance, the manifest keeps it.
8. **Group for the split:** `webcam_collection.py groups --manifest <all sessions>.csv --out provenance.csv`, then `dedup_group_split.py analyze --provenance` and `assign`. A part, a burst and a whole session always land in one split.

## Stop rules

Stop and ask if consent is unclear, if a part appears in a session already assigned to another split, if images are below 720 px, or if the validator reports anything. Do not use these images to tune thresholds on the test split.
