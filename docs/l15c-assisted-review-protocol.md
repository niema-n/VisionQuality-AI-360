# L15C: AI-assisted review of the 60 images (ADOPTED 2026-12-23 by the owner, academic exploration only)

**This is a revision of the light protocol that reduces your work from 60 images to 11, at the price of independence.** It is prepared, not applied: `taxonomy_rules.json` carries `assisted_protocol.status = "proposed"`, and the preflight **refuses** a `PASS_ASSISTED` report until you adopt it. Everything stays labelled **AI-assisted, not independent, not a full human review of every image**.

## What the AI already did (evidence kept, nothing re-run)

- Frozen proposals for all 60 images, SHA-256 `fe85c88d...d16c` (blind, before the originals were read); first 60 images under v1 and v2, CVAT tasks 126, 127, 130, 132 untouched.
- **Re-examined only the uncertain or low-confidence cases** (3 of 60), on 8x zoomed, contrast-enhanced crops of the full-resolution frames: SC-032 low -> high (a flat countersunk head is visible), SC-048 low -> high (a small countersunk head with a bright rim), SC-033 unclear -> screw but **still low** (a flaring end is visible, washed out by glare and cut by the box). The frozen file is not edited: `ai_reexamination.json` overrides those three rows and the merged file records the old decision.

## What is pre-filled and what reaches you

`assisted_review.json` (`kind: ai_assisted`, `independent: false`): 59 boxes `auto` (high confidence, agrees with the original class), **1 box to arbitrate** (SC-033), plus an **audit of 10 AI-accepted boxes** (5 Bolt, 5 Screw, seed 42, never SC-001 or SC-002) so that the AI's error rate is measured rather than assumed. The audit boxes are **not** marked: you see them blind, like the rest.

**Your queue: 11 images** (`arbitration_queue.txt`): SC-004, 010, 019, 023, 031, 033, 039, 047, 053, 057, 060. The page shows no class and no AI proposal.

Also pre-filled in CVAT as an AI task, clearly named: "AI-ASSISTED PRE-FILL (not independent...)" in [project 22](http://localhost:8088/projects/22) : [task 133](http://localhost:8088/tasks/133); each note starts with `[AI-ASSISTED, NOT INDEPENDENT; ...]`. The human task 131 stays undecided.

## Outside assistance

You told me that the first two images already had ChatGPT's help. I take that as **SC-001 and SC-002 of this sample** (tell me if you meant others): they are recorded in the file (`outside_assistance`), excluded from the audit, and the report repeats it. Their AI-accepted decisions stand as AI-assisted only; two outside opinions are not an independent check.

## Scoring (implemented, tested; thresholds fixed in `taxonomy_rules.json`)

`assisted_review.py score` checks the provenance of your decisions exactly as for the light protocol (kind human, a person's name, `review_ui`, adopted rule version, manifest hash, times, every queue image decided once), then: after your arbitration, at most 3 boxes per class off the original class; and **at most 1 of the 10 audit boxes contradicted** by you. More than 1 means the AI cannot be trusted to pre-fill and the verdict is `AUDIT_FAIL`: a full human review is then required. Other verdicts: `FAIL`, `STOP_RULE_QUESTION` (disagreements cluster), `INVALID_PROVENANCE`. Success is `PASS_ASSISTED`, accepted by the preflight only after adoption.

## Limits, in plain words

- The AI wrote the rule, the tools and the proposals; a PASS_ASSISTED means "a person agreed with the AI on 11 boxes and did not contradict it on 10 audited ones", not that the other 49 were checked.
- 0 contradictions in 10 audited boxes still allows a true AI error rate near 0.26 (95 % upper bound); 1 of 10 allows about 0.4. The audit is a tripwire, not a guarantee.
- Same source, same contributor, box size visible, 360 px images, possible overlap with the AI's training data; the original labels are the contributor's.
- Valid only for the academic exploratory run; the final qualification still needs the independent webcam sets and full human reviews.

## To adopt (your decision)

Say so in writing (or set `assisted_protocol.status` to `adopted` yourself, with your approval noted). Then:

```
& ".\.venv-train\Scripts\python.exe" ".\services\ms02-computer-vision\tools\review_ui_server.py" --out ".\evidence\ms02-l15c\spot-check-v2" --reviewer "Prenom Nom" --only-file ".\evidence\ms02-l15c\spot-check-v2\arbitration_queue.txt"
# decide the 11 images (B S N W U X), then "Terminer et enregistrer" -> adjudication.json
& ".\.venv-train\Scripts\python.exe" ".\services\ms02-computer-vision\tools\assisted_review.py" score --out ".\evidence\ms02-l15c\spot-check-v2" --arbitration ".\evidence\ms02-l15c\spot-check-v2\adjudication.json"
```

The report is `report_assisted.json`; pass it to the launcher as `--spot-report ".\evidence\ms02-l15c\spot-check-v2\report_assisted.json"`. If you do not adopt the protocol, the light protocol (60 images, `light_review.py`) remains available.
