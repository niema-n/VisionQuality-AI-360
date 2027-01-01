# Scientific remediation for Screw

L08 evaluated the frozen PatchCore candidate on 160 official images.
It produced 66 true positives, 41 true negatives, 53 false negatives
and zero false positives. AUROC was 0.894 (95% CI 0.840–0.938).
Recall was 0.555 (Wilson 95% CI 0.465–0.641). The historical exposure
status remains unknown. MS02 requires human review for all Screw analyses.

The false negatives span all five observed defect types. The largest
counts were `thread_side` (16) and `manipulated_front` (15). Native
resolution, material highlights, viewpoint and thin defects are plausible
influences. The 256 × 256 resize may reduce the signal in small regions.
The frozen operating threshold may also trade sensitivity for fewer alerts.
These are hypotheses for future experiments.

1. Gather an independent cohort from several production lots, acquisition
   dates, station configurations and viewing angles. Capture normal
   production variation and enough examples of each critical defect.
   Have qualified reviewers annotate type and localization where feasible.
   Log exposure history and review disagreements. Keep groups from the same
   physical part or acquisition sequence together.
2. Separate development, operating-threshold validation and confirmation
   by part and lot. Prespecify the operating targets with process owners,
   sample-size calculations using confidence bounds, and the treatment of
   borderline images and unavailable ground truth. Reserve the confirmation
   lot through the end of candidate and threshold selection.
3. On development data, compare the frozen reference to changes in optical
   setup, stable orientation, resolution and region-scale treatments. Record
   performance by type, size, position and acquisition group. Determine
   whether the principal loss comes from weak image ranking, spatial
   localization or the fixed operating point.
4. Evaluate the final frozen policy once on the independent confirmation
   cohort. Report subgroup errors, uncertainty and the operator review
   workload. Keep human review as the default until the confirmation
   supports the policy and quality owners approve the operating rules.
