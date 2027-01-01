# Library test comparison before and after the migration

Same 35 test files (kept upstream-derived tests: Patchcore, Padim, components, feature extractor, engine, data utils and validators, callbacks, pre/post-processing, helpers), same test sources, offline (`--network none`, `HF_HUB_OFFLINE=1`).

| | Before | After |
|---|---|---|
| Environment | historical image `anomalib-studio-cpu:baseline`, embedded `src/anomalib` 2.9.1.dev0 mounted | image built from the clean `git archive` of the final commit, `anomalib==2.9.0` from PyPI, no `src/` |
| Outcome | 562 passed, 42 failed, 1 error, 0 skipped | 562 passed, 42 failed, 1 error, 0 skipped |
| Test IDs | `test-ids-before.txt` (605 lines) | `test-ids-after.txt` (605 lines), **byte-identical outcomes per test ID** |

Findings made on the way (fixed, not hidden):
- the first run on the new image failed `test_visualizer::test_add_images` because the optional `tensorboard` extra (an Anomalib logger) was absent; it is installed in the test stage only (not in the runtime image);
- the MS04 Gold test needed `pyarrow`, which the historical image provided; `pyarrow` and `joblib` are now installed (already pinned) in the base image.

The 42 failures and the 1 collection error are **pre-existing and not resolved**: the identical set fails in the historical image. The former `dev/README.md` attributed them to the offline container (tests that download pretrained weights) and to the missing `pytest-mock` plugin; I did not re-classify each one. They are not regressions of this migration.

Relevance of the kept tests: they exercise Anomalib itself, which is now an external library; they are kept only as a compatibility smoke suite for the pinned version (run with `docker/ms02-base/run_library_tests.sh`). The tests that matter for this application are the service tests: MS02 `test_vision`, `test_registry_models`, `test_worker`, `test_gold` (29 passed on the new image), MS01 (6 passed), MS04 governance/catalogue (4 passed).
