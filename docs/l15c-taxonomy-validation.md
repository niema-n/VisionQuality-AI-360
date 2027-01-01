# L15C: taxonomy check and human validation (2026-12-22)

Classes: **Bolt, Nut, Screw, Washer**. One decision list serves every source, the webcam guide and the spot check, so that a label means the same thing everywhere.

## Decision list (thread length alone never decides)

1. Recess drive (slot, Phillips, Torx, hexagon socket) on a countersunk, pan, button or cheese head: **Screw**.
2. Sharp point, wood or self-tapping thread: **Screw**.
3. Hexagon, square, flange, carriage, eye or U fastener made for a nut: **Bolt** if a nut is paired, the shank has a plain grip, or it is a carriage, eye or U type. A fully threaded hex-head part alone is by designation a Screw but weak: mark it disputed.
4. A nut or washer in the same photograph proves nothing without another cue.
5. **Nut**: internally threaded. **Washer**: flat or spring ring, boxed on its own even when seated on a bolt.
6. Two cues in conflict: dispute, do not guess.

## Mapping audit: what each source's label means against the list

| Source / class | Reading | Consistent with the list? | Residual risk |
|---|---|---|---|
| MVTec type_001 to 006 | wood and chipboard screws, countersunk recess drive, pointed | Yes (rules 1, 2) | none |
| MVTec type_008 | black button head with hexagon socket, flange, threaded shank | **Yes, explicitly rule 1** (hexagon-socket recess on a button head); the older README called it "bolt" by thread length, which the list rejects | none; visual check of 18 instances on 2026-12-22 |
| MVTec type_012, 013 | small pan-head machine screws, Phillips or Torx | Yes (rule 1) | none |
| MVTec type_007, 009, 010, 011 | hexagon nuts | Yes (rule 5) | none |
| Mendeley `Bolt` | hex-head bolts photographed alone (product photos) and bolt heads with their nuts in a steel connection | Partly: connection bolts yes (nut paired, rule 3); a fully threaded hex bolt alone is "weak" by rule 3 | some standalone product photos would be Screw by designation. Recommended: a 20-box check of the Mendeley product photos before it carries the whole Bolt class (not prepared: it needs the same blind tool on another source) |
| Roboflow mech. fasteners `bolt` / `screw` | contributor's cut: short hex head = bolt, long thin threaded part = screw | **Unknown**: the cut is length-driven and the list forbids length alone | the blind spot check below decides |
| Roboflow mech. fasteners `nut`, `washer` | hex nut, flat washer | Yes (rule 5) | none |
| Roboflow Fastener OD `undefined` | screws, heads, nuts at random | No | source NO-GO |
| Zenodo `Bolt` | socket-head cap, button and countersunk screws called bolt | **No** (rule 1 makes them Screw) | source NO-GO |
| ARG_FIXINGS_3 | four classes by name | not audited per box | needs its 62-image and polygon review |

## Spot check of the Roboflow mechanical fasteners bolt/screw cut

Blind, stratified, two reviewers, traceable to the original labels.

- **Where**: CVAT project 20 "Bolt/Screw spot check - blind review...", tasks 126 (reviewer 1) and 127 (reviewer 2), 60 identical images each, one preloaded box with the neutral label `fastener` and the attributes `decision` (bolt, screw, nut, washer, unclear, not_a_fastener), `cue` and `note`. The guide with the decision list is attached to the project. URL: http://localhost:8088/projects/20.
- **Design**: 30 Bolt and 30 Screw boxes of the 2,153 usable images, one image per pixel group across both classes (so no augmented copy of a drawn photo), three equal-count box-size tertiles (10 per class and tertile) and the contributor's split respected in proportion; images renamed `SC-001...` in random order so nothing reveals the class. Seed 42; `bolt_screw_review.py select` regenerates the same draw.
- **Traceability**: `evidence/ms02-l15c/spot-check/review_manifest.csv` (outside CVAT) gives for every neutral image its source file name and SHA-256, the SHA-256 of the original label file, the original YOLO line and class, the pixel group, the contributor's split, the size tertile and the project 17 task and frame (all 60 resolved). Project 17 and the original annotations are untouched.
- **Procedure for each reviewer**: open your task, for each of the 60 boxes set `decision` by the list above and `cue`, do not move the box, do not open project 17, do not talk to the other reviewer until both are done. Use `unclear` when the head cannot be seen: that counts as a disagreement with the original, deliberately.
- **Scoring**: `python services/ms02-computer-vision/tools/bolt_screw_review.py score --out evidence/ms02-l15c/spot-check --password-file <file>`. A box counts as agreeing only when both reviewers chose the original class. **Proposed rule, to sign before anyone looks at results: a class passes with at most 3 of its 30 boxes decided otherwise** (27 of 30 agreeing gives a 95 % Wilson lower bound of 0.74; 30 of 30 gives 0.886); the verdict is PASS only if bolt and screw both pass and no box is undecided. The report also gives the confusion matrix and the two reviewers' agreement. 6 unit tests cover selection, blindness, traceability and scoring.
- **If it fails**: the failing class of this source is relabelled in CVAT, down-weighted, or dropped from the exploratory bundle; mapping and decision list are not bent to fit the source.
- **Limit**: 30 boxes per class bound the disagreement rate, they do not prove the rest of the 2,153 images; the box size tells part of the answer even blind (screws are long), so a PASS says the cut agrees with the list on these cues, not that the list was applied from heads alone.

## What you sign

| Gate | What it records | Evidence |
|---|---|---|
| `taxonomy_signoff` | the decision list above is the project's; MVTec 008 stays Screw; the audit table is accepted | this page |
| `bolt_screw_spot_check` | PASS or FAIL of the rule above, by two named reviewers, with the report SHA-256 | `report.json` of the spot check |
| Mendeley Bolt | accepted as is, or checked on 20 product photos first | your decision |
| `washer_strategy_review` | the Washer strategy of [l15c-exploratory-training.md](l15c-exploratory-training.md) | that page |
