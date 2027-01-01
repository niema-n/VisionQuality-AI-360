# L15C: Bolt / Screw rule 3, v2 adopted, v1 superseded (kept) - 2026-12-22

Machine-readable and versioned in [taxonomy_rules.json](../services/ms02-computer-vision/tools/taxonomy_rules.json). Rules 1, 2, 4, 5 and 6 of [l15c-taxonomy-validation.md](l15c-taxonomy-validation.md) are unchanged. **v2 was adopted on 2026-12-22 on the owner's written instruction, for the academic exploration only**; v1 is superseded and kept, in the history and as the evidence of the conflict.

| | Rule 3 |
|---|---|
| **v1 (superseded)** | Hexagon, square, flange, carriage, eye or U fastener made for a nut: **Bolt** if a nut is paired, the shank has a plain grip, or it is a carriage, eye or U type. A fully threaded hex-head part alone is by designation a Screw but weak (cue `fully_threaded_hex`, best decision, dispute-level). |
| **v2 (adopted)** | A hexagon-head or square-head fastener made to be turned with a wrench is a **Bolt**, even threaded over its whole length and seen without a nut. Carriage, eye and U fasteners are **Bolt**. Rules 1 and 2 still come first: a recess drive in the head (hexagon socket, Torx, Phillips, slot), a sharp or self-tapping point (hexagon-head tapping or wood screws), or a countersunk, pan, button or cheese head make it a **Screw**. Flange hexagon heads are Bolt, marked `disputed` if unsure. |

## Scope and exceptions

v2 is a **visual convention for this project's detector, not a universal mechanical definition**. Standards classify fully threaded hexagon-head parts as screws (for example ISO 4017) and partly threaded ones as bolts (ISO 4014); the convention follows head type because a detector sees heads, not thread length, and because the main Bolt source cuts the same way. Exceptions that stay Screw: hexagon socket or any recess in the head (rule 1), pointed or self-tapping tip (rule 2), countersunk, pan, button or cheese head (rule 1). Head not visible: `unclear`. A reader who needs the mechanical term must not take a label of this dataset for it.

## Consistency with the sources (checked, not assumed)

| Source | Under v2 | Note |
|---|---|---|
| Mechanical Fasteners | consistent: `bolt` = plain hexagon head, thread over nearly the whole shank; `screw` = countersunk head on a slender shank (60 of 60 viewed boxes follow this) | under v1 the 30 bolts were Screw-by-designation; this conflict is the reason for v2 |
| Mendeley bolts | consistent: hexagon-head bolts, in connections and as product photos; v2 removes the "weak" standalone case | only the images already viewed were looked at, not all 768 |
| MVTec type 008 | **unchanged: Screw**, by rule 1 (hexagon-socket recess in a button head), which v2 lists as an exception; types 001-006 pointed (rule 2); 012-013 recess drives (rule 1) | v2 does not touch MVTec |
| Zenodo `Bolt` | still NO-GO: its socket-head cap, button and countersunk screws are Screw by rule 1, v2 or not | |
| Webcam guide (`cvat_webcam_setup.py`, CVAT projects 8 and 15) | now v2, from the single source; a test checks it | |
| ARG_FIXINGS_3 | not audited per box; stays HOLD | |

## Done on adoption (all four, plus the CVAT guides)

1. `taxonomy_rules.json`: v2 `status` -> `adopted`, v1 -> `superseded` (kept).
2. `cvat_webcam_setup.py` GUIDE rule 3 and the guides of CVAT projects 8 and 15 replaced by the v2 text; `bolt_screw_review.guide_for("v2")` already produces the review guide.
3. `external_sources.json`: a note on Mechanical Fasteners recording that its bolt/screw cut follows v2.
4. The exploratory receipt: `taxonomy_signoff` is not a gate of the exploratory notebook, but the receipt `note` records the rule version in force.
Every new label, review and sample says which version it used. Synchronised: `taxonomy_rules.json`, the webcam guide (single source: `adopted_rule_3()`), the guides of CVAT projects 8, 15 and 21 (`--sync-guide`), the Mechanical Fasteners note. Left as historical: CVAT project 20 and its tasks 126, 127, 130 (v1 guide).
