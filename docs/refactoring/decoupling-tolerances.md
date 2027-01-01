# Tolerances for the Anomalib decoupling comparison (written before any comparison run)

Historical environment: `anomalib-studio-cpu:baseline` (embedded `src/anomalib` 2.9.1.dev0).
New environment: `vq360-ms02-base:cpu` (PyPI `anomalib==2.9.0`, every transitive version pinned in `docker/ms02-base/constraints.txt`).
Same artefacts (read-only mounts), same fixture images, same preprocessing (`benchmark/models.py`), same thresholds, CPU, 4 threads, `torch.use_deterministic_algorithms(True)`.

| Quantity | Pass criterion | Rationale |
|---|---|---|
| Image score | `abs(new - old) <= 1e-6 * max(1, abs(old))` | same torch, same weights: expected bit-identical; 1e-6 relative covers a different glibc/BLAS build |
| Anomaly map | `max abs diff <= 1e-5` and identical shape | float32 accumulations |
| Decision (score vs frozen threshold) | **identical on every image, no tolerance** | a flipped decision is a failure whatever the score difference |
| Load | `load_state_dict(strict=True)` succeeds, SHA-256 of each artefact unchanged | no key migration allowed |
| Inference time | reported only, median of 5 timed runs after 2 warm-ups; flagged if the new median is more than 25 % slower | the machine is shared, timings are noisy; not a pass/fail on its own |

Outcome rules: a score or map outside tolerance, or any flipped decision, makes the decoupling **NO-GO**. No model is retrained or re-calibrated to mask a difference; a failing artefact is reported as is.
