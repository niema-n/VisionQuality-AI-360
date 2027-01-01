# L08 evaluation protocol

Before opening a test manifest, pin the Git sources and the nine model artifacts,
Gold versions, preprocessing settings, image and pixel thresholds from
`frozen-l08.json`. Verify each model artifact against the recorded SHA-256.
Evaluate per product and candidate. Report official and primary subsets
separately. Retain the historical exposure fields and their unknown states.
The primary subset indicates the state recorded in Gold and cannot establish
historical blindness.

Use the complete official test and its defined primary subset at their
original labels and masks. Resize images as in L07 and project raw anomaly
maps to the native image geometry with bilinear interpolation. Use original
binary masks, and document the grid alignment. Freeze all model and operating
threshold choices before either test is run.

| Level | Metrics and rules |
| --- | --- |
| Image ranking | AUROC from raw scores and average precision with anomalous images as positives. |
| Image operating point | Recall, precision, F1 and FPR from the frozen image threshold using `score > threshold`. Publish TP, FP, TN and FN. |
| Pixel ranking | Pixel AUROC from native-grid scores and labels. Compute AUPRO as normalized area under mean per-region overlap versus pixel FPR clipped at 0.30. Use 8-connected ground-truth components. |
| Pixel operating point | Dice and IoU on anomalous images with valid masks using the frozen pixel threshold. Report the aggregation rule and number of images. |

Pixel metrics apply to PatchCore and PaDiM. The image-level baseline produces
only an image score. Report undefined metrics when class support, ground-truth
regions or a valid denominator are missing. Retain counts behind any aggregates.
Use 2,000 bootstrap replicates with seed 42 for percentile 95% intervals
on image AUROC and AP. Sample duplicate groups intact within class-composition
strata. Use Wilson 95% binomial intervals for image-level proportions.

Compare to the proposed image-level targets of AUROC ≥ 0.90, recall ≥ 0.90,
FPR ≤ 0.10 and CPU latency P95 ≤ 2 s. Report the evidence and uncertainty
independently of those targets. Save test scores and predictions only in the
separate L08 evaluation artifacts.

## Locked implementation details

- Higher raw scores indicate increasing anomalousness. Apply the L07
  configuration and strict operating thresholds. A single official inference
  supplies both official and primary results. Check the primary manifest
  against the official identities and documented exclusions.
- Use exact tie grouping and non-interpolated image AP. Mark ranking
  metrics unavailable if a class is missing. Attach Wilson intervals to
  precision, recall, specificity, FPR and FNR. For AUROC/AP, resample whole
  duplicate groups within strata defined by their class composition.
- Measure CPU inference from in-memory encoded PNG through the frozen
  preprocessing and raw prediction, after five predictions on a synthetic
  zero image. Report the L07 fit time, model size and RSS alongside L08 RSS.
- Project scores to native dimensions with Pillow floating-point bilinear
  interpolation using pixel-centre correspondence. Keep native binary
  masks. Pixel AUROC, AP and PRO use 65,536 fixed bins of the monotone
  coordinate score / (1 + score) for finite nonnegative scores. Scores
  sharing a bin share one ranking threshold. Report the maximum AUROC tie
  error implied by those bins. AP and AUPRO are also approximate.
- Pool foreground and background histograms one image at a time. Weight
  connected foreground components equally for PRO. Interpolate at FPR 0.30
  and divide the trapezoidal area by 0.30. Dice/IoU use the unquantized scores
  and frozen pixel threshold. Average over anomalous images with foreground.
- Use the official cohort for the indicative gate and exploratory Pareto
  comparison. Maximize AUROC and recall and minimize FPR and P95. Dominance
  requires at least as good on all four and better on at least one. Report
  primary results separately. Weight each product equally in per-model
  macro summaries when the metric is defined on all three products. Keep
  raw scores within their cohort.
- Save image scores and raw maps for replay without model inference. Scale
  each illustrative heatmap for display only. Confidence intervals are per
  cohort and exploratory.

[AP definition](https://sklearn.org/stable/modules/generated/sklearn.metrics.average_precision_score.html)
[Anomalib AUPRO reference](https://anomalib.readthedocs.io/en/v1.1.3/markdown/guides/reference/metrics/index.html)
