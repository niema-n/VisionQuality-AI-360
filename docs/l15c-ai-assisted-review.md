# L15C: AI-assisted bolt/screw review of the 60 spot-check images (2026-12-22)

**This is an AI proposal, not a human validation.** It does not replace, count as, or complete the two independent human reviews of CVAT project 20, and it signs nothing. The human tasks 126 and 127 were not modified (re-read after the AI task was created: 60 of 60 boxes still `undecided` in both).

## What was done

1. The 60 frames and boxes of task 126 were fetched through the CVAT API (not from the manifest). I looked at each piece on enlarged crops with the box drawn, **without opening the original classes**: `review_manifest.csv` was not read until the proposals file was written and hashed (`evidence/ms02-l15c/spot-check/ai_review/ai_proposals.json`, SHA-256 `91c3a84d...2907` as stored).
2. For each image: `decision`, `cue`, `note` (the visual reason) and a `confidence` (high or low), by the project's decision list, with `unclear` reserved for insufficient evidence. Nothing needed `unclear`: every head was visible.
3. A separate task was created in the same project: **task 130** "AI PROPOSALS (Claude) - NOT a human validation, not a reviewer, do not score", with the 60 proposals preloaded. `score` never reads it (it is not in `cvat_state.json`), and the reviewers should not open it before they finish.
4. Only then were the proposals compared with the original classes (`ai_comparison.json`, `human_queue.csv`).

## Result

| Original class | Boxes | AI agrees | AI decided | AI confidence |
|---|---|---|---|---|
| Screw | 30 | **30** (Wilson 95 %: 0.886 to 1.0) | screw 30 | high 30 (countersunk head on a slender shank) |
| Bolt | 30 | **0** (0 to 0.114) | screw 30 | low 30 (hexagon head, thread over nearly the whole shank, no nut, no plain grip) |

**The split is perfect, and it is a head-type split**: the contributor's "screw" is the long countersunk-head part, the contributor's "bolt" is the short hexagon-head, fully threaded part. The project's decision list (rule 3) calls a fully threaded hexagon-head part found alone **a Screw by designation, weak, to be disputed**. So the AI follows the list literally and disagrees with all 30 contributor "bolts", but with **low** confidence: it is the rule that is in question, not the pictures. No other disagreement exists (no unclear, no high-confidence disagreement).

Priority list for a human (`human_queue.csv`, 30 rows, all priority 2: AI disagrees with low confidence; priority 1 and 3 are empty): the 30 hexagon-head images, sorted by name, each with the AI's visual reason and its size tertile. One decision settles them all, because they share the same cue.

## The human decision this exposes (yours, not mine)

For a fully threaded hexagon-head part with no nut and no plain grip:
- **Keep rule 3** (Screw by designation): then the mechanical-fasteners "bolt" class is mislabeled for the project. The blind human review would very likely FAIL the pre-signed tolerance (at most 3 of 30 off), the class is relabelled Screw or dropped, and Washer then depends on keeping the rest of that source. The same question applies to the Mendeley bolts that are fully threaded hexagon bolts photographed alone.
- **Amend rule 3** (hexagon-head fully threaded counts as Bolt): then the contributor's cut matches the project, and the review would PASS, but every Screw/Bolt label elsewhere (MVTec type 008 and the webcam guide) must be rechecked against the new wording before anything is trained.

Neither choice is validated by the AI. The two human reviewers still have to apply the list as written, blind; if they find the same pattern, that is the evidence for the decision.

## Limits and risks of bias

- **Not independent**: the same assistant that wrote the decision list, the review design and the tools made the proposals. It tends to apply its own rule literally and cannot be a second opinion on that rule.
- **Not blind in every sense**: the box size and aspect ratio are visible and carry the class in this source (screws are long, bolts short); I could not unsee shapes, and the neutral file names hide nothing about geometry.
- **Resolution**: 360 px; countersunk drives (slot, Phillips) are not resolvable, so no `recess_drive` cue is claimed; hexagon heads are clear but thread details are soft.
- **Single view, no context**: no nut, washer or grip information beyond the crop; rule 4 gives no help.
- **Possible training-data overlap**: the model may have seen public versions of these datasets; that cannot be excluded or measured.
- **Confidence is my own judgement**, not a calibrated probability; no accuracy figure for the AI exists.
- **A comparison with the original labels is not a ground truth**: the originals are the contributor's, also unverified.

## Semi-automatic protocol for an academic exploratory training

1. **Humans stay the gate.** `bolt_screw_spot_check` = GO only from a PASS report of two independent human reviewers (preflight already refuses otherwise). An AI result may be attached as supporting evidence, never counted.
2. **AI for triage, humans for decisions.** AI proposals (frozen and hashed before any original label is read) order a human queue: disagreements and `unclear` first, weak agreements next. Humans adjudicate the queue and a random sample of the high-confidence agreements, so that the AI's own error rate is measured instead of assumed.
3. **Settle the taxonomy rule first.** When a whole group of images turns on one wording (as here), the project owner decides the rule once, in writing, and the AI queue is re-run under the written rule.
4. **Scale only after measurement.** The AI may propose on the remaining 2,153 images only if the human adjudication of this queue shows its high-confidence calls hold; proposals stay proposals until a human accepts them, and nothing AI-proposed enters a bundle as a label.
5. **Record everything**: proposals file and hash, model and date, queue, adjudications with reviewer identity, the rule version in force.

## Addendum: second look under rule 3 v2 (PROPOSED), results kept apart

The first results above are **kept unchanged** as the evidence of the taxonomy conflict (`ai_proposals.json`, `ai_comparison.json`, `human_queue.csv`, task 130, tasks 126 and 127 untouched).

I looked again at the same 60 frames with the v2 criteria in mind (recess in the head, sharp or self-tapping point, countersunk/pan/button/cheese head, otherwise plain hexagon head), and wrote `ai_proposals_v2.json` before comparing: the 30 countersunk parts stay Screw, and the 30 plain hexagon-head parts become Bolt; none shows a recess, a point or a flange at 360 px. The comparison (`ai_comparison_v2.json`, `human_queue_v2.csv`) gives 60 of 60 agreement and an empty queue.

**This agreement is by construction and proves nothing about generalisation**: v2 was chosen because it follows the contributor's head-type cut, and the same 60 images were used to see the conflict. It must not be quoted as validation of the rule, of the labels or of the AI. Only an independent sample can test v2: it is prepared in `evidence/ms02-l15c/spot-check-v2/` ([l15c-light-qualification-proposal.md](l15c-light-qualification-proposal.md)).
