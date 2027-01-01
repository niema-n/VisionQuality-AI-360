# L15C.2: what is done, what is measured, what only a person can do (2026-12-22)

## Adopted (owner's written instruction, academic exploration only)

Rule 3 **v2** (hexagon head = Bolt even fully threaded; recess, point, countersunk/pan/button/cheese head stay Screw) and the **light protocol** (one human blind review, frozen AI proposals, targeted second look). v1 and the first 60-image results are kept as the evidence of the conflict. [l15c-taxonomy-rules.md](l15c-taxonomy-rules.md), [l15c-light-qualification-proposal.md](l15c-light-qualification-proposal.md). Synchronised: `taxonomy_rules.json`, the webcam guide (one source), CVAT guides 8, 15 and 21, the Mechanical Fasteners note. Thresholds live in `taxonomy_rules.json` (`light_protocol`): 30 + 30 boxes, at most 3 per class off the original class, none undecided; no command-line option changes them.

## CVAT (http://localhost:8088, account `vq-reviewer`)

| What | Link | State |
|---|---|---|
| **Human review of the 60 new images** | [project 22](http://localhost:8088/projects/22), [task 131](http://localhost:8088/tasks/131) | 60 boxes preloaded `undecided`, guide v2 |
| AI proposals, same images (not for the human to open first) | [task 132](http://localhost:8088/tasks/132) | "AI PROPOSALS (Claude) - NOT a human validation", hash equals the frozen file |
| Historical, untouched | [project 20](http://localhost:8088/projects/20): tasks 126, 127 (60 undecided each), 130 (AI v1) | v1 guide |
| Guides synchronised to v2 | projects [8](http://localhost:8088/projects/8), [15](http://localhost:8088/projects/15), [21](http://localhost:8088/projects/21) | done |

**Faster than CVAT**: a local page with one key per decision (B S N W U X), crop with the box, no class and no AI shown: `review_ui_server.py` (below). It writes the decisions with the reviewer's name, tool, rule version, manifest hash and times; `light_review.py` refuses anything else.

## Measured (AI side only, not a human validation)

- **Frozen before the comparison**: `evidence/ms02-l15c/spot-check-v2/ai_review/ai_proposals_v2_sample.json`, SHA-256 `fe85c88d...d16c` (`ai_freeze.json`, 2026-12-22 17:11 UTC). The manifest with the original classes was not opened before it.
- **Independent sample** (no group or photo shared with the first 60): AI agrees with the contributor's class on **59 of 60** (Bolt 30/30, Wilson 95 % 0.886 to 1.0; Screw 29/30, 0.833 to 0.994); one `unclear` (SC-033, head lost in glare). Human queue (`human_queue_sample.csv`): SC-033 (priority 1) and SC-032, SC-048 (weak agreements, priority 3).
- Limits unchanged: same source, same contributor, box size visible, AI not independent of the rules. This is consistency of v2 with the source, not a validation of either.
- Earlier, on the first 60 under v2: 60/60 by construction, not evidence.

## Tests

`test_light_review` (14: provenance, frozen hash, AI-as-human refused, version, thresholds, second look, cluster stop), `test_review_ui_server` (6: no class or source name sent, AI-like names refused, provenance accepted, adjudication), `test_local_train` (15: benchmark gate, resources, view, budget, resume), `test_bolt_screw_review` (11): all green; ruff clean; 35 frozen files identical. No human decision was simulated: tests use synthetic fixtures only.

## Remaining conditions (examined)

- **Dataset rights**: unchanged and still to be written by you (`source_rights_review`): Mendeley CC BY 4.0 (part of its product photos look scraped), Mechanical Fasteners CC BY 4.0 declared by the uploader (image rights unverifiable), MVTec CC BY-NC-SA 4.0 academic. [l15c1-new-sources.md](l15c1-new-sources.md).
- **Ultralytics**: package 8.4.250 is AGPL-3.0 (metadata and licence file read); the YOLO26 weights are AGPL-3.0 per the Ultralytics pages; `yolo26n.pt` is fetched by Ultralytics at the first run, so its own licence file is not on disk. Your decision `ultralytics_license_review`. [l15c-yolo-license.md](l15c-yolo-license.md).
- **Washer rebalancing**: re-checked today from the real plan, unchanged: Washer 200 images in train, 378 in the list (15.0 %), longest repeat 2, validation (496 images, 43 Washer boxes) untouched. Single source and single setup: Washer figures stay a smoke test. `washer_strategy_review` is yours.

## Resources (measured now, nothing stopped)

| | Now | Needed |
|---|---|---|
| RAM free | **1.0 GB** of 31.6 GB | **8 GB** (floor kept) |
| Disk free | 71.8 GB | 10 GB |
| CPU | 12 threads, about 85 % load | idle preferred |
| Docker | 11 GB across containers (largest: `p1ocr` 3.3 GB, CVAT 1.3 + 1.1 GB) | |
| Ollama | `qwen3-vl:4b-instruct` loaded (not mine) | `ollama stop qwen3-vl:4b-instruct` frees it, when its owner agrees |

**The 8 GB floor is not met right now** and the launcher will refuse. MaintiDoc, Ollama, the `p1ocr` container and the other projects were not touched; closing the loaded Ollama model and the big containers is your call.

## Exact commands (Windows PowerShell, repository root)

```
# 1. Human blind review of the 60 new images (fast page). Use your own name.
& ".\.venv-train\Scripts\python.exe" ".\services\ms02-computer-vision\tools\review_ui_server.py" --out ".\evidence\ms02-l15c\spot-check-v2" --reviewer "Prenom Nom"
# open the printed address, press B S N W U X, click "Terminer et enregistrer"

# 2. Score (reads the AI file only through its frozen hash)
& ".\.venv-train\Scripts\python.exe" ".\services\ms02-computer-vision\tools\light_review.py" score --out ".\evidence\ms02-l15c\spot-check-v2" --human ".\evidence\ms02-l15c\spot-check-v2\human_decisions.json" --ai ".\evidence\ms02-l15c\spot-check-v2\ai_review\ai_proposals_v2_sample.json" --freeze ".\evidence\ms02-l15c\spot-check-v2\ai_review\ai_freeze.json"
# PENDING_SECOND_LOOK writes second_look.txt: a second look (another person, or you after a delay)
& ".\.venv-train\Scripts\python.exe" ".\services\ms02-computer-vision\tools\review_ui_server.py" --out ".\evidence\ms02-l15c\spot-check-v2" --reviewer "Second Name" --only-file ".\evidence\ms02-l15c\spot-check-v2\second_look.txt"
# then repeat the score with: --adjudication ".\evidence\ms02-l15c\spot-check-v2\adjudication.json"
# (CVAT instead of the page: light_review.py export-cvat --out ... --task 131 --reviewer "Prenom Nom" --password-file ..\cvat-v2.86.0\.vq-state\vq-reviewer-password)

# 3. Sign (by hand, in your own words) the five gates and decision in datasets\external\_exploratory\qualification.local.json, then:
& ".\.venv-train\Scripts\python.exe" ".\services\ms02-computer-vision\tools\local_train.py" resources

# 4. Benchmark (refuses unless every gate is GO, the report says PASS, RAM >= 8 GB)
& ".\.venv-train\Scripts\python.exe" ".\services\ms02-computer-vision\tools\local_train.py" benchmark --receipt ".\datasets\external\_exploratory\qualification.local.json" --bundle-zip ".\datasets\external\_exploratory\bundle.zip" --bundle-dir ".\datasets\external\_exploratory\bundle" --spot-report ".\evidence\ms02-l15c\spot-check-v2\report.json" --execute

# 5. Training YOLO26n, CONDITIONAL on the benchmark: the same command with `train` refuses unless the benchmark result exists,
#    was not stopped, timed training and validation, covered the four classes, stayed under 90 % of the memory limit,
#    and the estimated duration fits max_hours (raise max_hours in the signed receipt from `estimate` first)
& ".\.venv-train\Scripts\python.exe" ".\services\ms02-computer-vision\tools\local_train.py" train --receipt ".\datasets\external\_exploratory\qualification.local.json" --bundle-zip ".\datasets\external\_exploratory\bundle.zip" --bundle-dir ".\datasets\external\_exploratory\bundle" --spot-report ".\evidence\ms02-l15c\spot-check-v2\report.json" --execute
```

## The only human actions still needed

1. Review the 60 images yourself (or have one person do it), blind, with the page or CVAT task 131, then run the score; do the second look if asked.
2. Write `GO` yourself in `exploratory_training_authorized`, `source_rights_review`, `bolt_screw_spot_check`, `ultralytics_license_review`, `washer_strategy_review`, then `decision`.
3. Free memory (8 GB) when you decide to.
4. After the benchmark, read `runs\l15c2\benchmark\benchmark_result.json`, set the final `max_hours`, then run step 5.
