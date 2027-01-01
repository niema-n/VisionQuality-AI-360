# L15C: lighter exploratory qualification with AI review and targeted human control (ADOPTED 2026-12-22, academic exploration only)

**Approved by the owner on 2026-12-22 for the academic exploration only; implemented in `light_review.py` and `review_ui_server.py` (see [l15c-launch-checklist.md](l15c-launch-checklist.md)).** It changes the evidence behind one gate (`bolt_screw_spot_check`), nothing else. No gate is signed here, no check is bypassed: the preflight still demands a PASS report and every other gate stays PENDING until a person writes GO.

## What is prepared

- **A new independent sample** for rule 3 v2: `evidence/ms02-l15c/spot-check-v2/` (`review_manifest.csv`, committed; images git-ignored), 30 Bolt and 30 Screw from Mechanical Fasteners, seed 7, **no pixel group and no photo shared with the first 60**, same stratification (size tertiles, contributor split), neutral names `SC-001...`. The first 60 are not reused as evidence of generalisation.
- **No CVAT object created yet** for it: its guide carries a rule that is not adopted. After approval: `bolt_screw_review.py cvat --out evidence/ms02-l15c/spot-check-v2 --password-file <file> --reviewers 1 --rules v2` (project name and guide say "rule 3 v2 PROPOSED, independent sample").

## Proposed protocol

1. **Owner decision on the rule**, in writing: adopt v2 ([l15c-taxonomy-rules.md](l15c-taxonomy-rules.md)) or keep v1 and relabel.
2. **AI blind proposals first**: I view the 60 new frames from the CVAT API, write `decision`, `cue`, `note`, `confidence` into a file that is hashed **before** the manifest (original classes) is opened. They go in a separate AI task, never shown to the human.
3. **Human blind review**: one person reviews the 60 images alone, applying the guide, without the AI task or the originals.
4. **Targeted second look**: only where the human, the AI and the original do not all agree, a second human (or the same person after a delay) adjudicates; the full second review of the earlier protocol is replaced by this.
5. **Pass rule (unchanged)**: the human decisions agree with the original class on all but 3 of 30 per class and no box is `unclear`-undecided. The report also gives the human-AI agreement and the confusion matrices. A disagreement that groups on one cue (as the hexagon heads did) stops the process for a rule decision instead of being counted as noise.
6. **Record**: rule version, hashes of the proposals and of the manifest, reviewer identity, dates; the receipt `note` states that the light protocol was used.

## Limits, stated explicitly

- One human is weaker than two: label noise and one person's reading cannot be separated; the sample bounds the disagreement rate of this source only (Wilson interval: 3 of 30 off still allows a true rate near 0.2 at the upper bound).
- It validates nothing about Mendeley, MVTec or the other 2,100 images, and nothing about the AI: the AI is a triage aid whose calls are checked, not a reviewer.
- The AI wrote the rules and the tools, reads box geometry that betrays the class, sees 360 px images, and may have seen these public datasets: its agreement is not independent evidence.
- The rule v2 is a convention; a PASS means the labels follow it, not that they follow a mechanical standard.
- The result supports an **exploratory academic run only**. The final qualification still needs the independent webcam valid and test sets, two human reviewers and its own gates.

## Decisions still needed to launch the CPU benchmark

1. Rule 3: adopt v2, or keep v1 (then relabel or drop the mechanical-fasteners Bolt class and decide about Washer).
2. Approve this light protocol, or keep two full human reviews (tasks 126 and 127 remain as they are, v1 guide).
3. Do the human review (60 new images if v2; the old 60 if you keep the two-reviewer route) until `score` prints PASS.
4. Write `GO` yourself in `exploratory_training_authorized`, `source_rights_review`, `bolt_screw_spot_check`, `ultralytics_license_review`, `washer_strategy_review`, then `decision`, in `datasets/external/_exploratory/qualification.local.json` (provisional `max_hours` 2 is already there).
5. Free memory or lower the launcher's RAM floor (8 GB free required at launch; about 5 to 9 GB free recently); MaintiDoc, Ollama and the other projects are untouched.
6. Run the PowerShell benchmark command of [l15c2-local-cpu.md](l15c2-local-cpu.md); the 30 epochs wait for the benchmark result.
