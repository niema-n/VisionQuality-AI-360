# Third-party material: Anomalib compatibility tests

Not part of VisionQuality AI 360. These files come from **Anomalib** (Copyright (C) 2022-2026 Intel Corporation and
contributors, Apache-2.0, https://github.com/open-edge-platform/anomalib) with their copyright headers intact. They were
kept only to check, offline, that the **pinned library** (`anomalib==2.9.0`, installed from PyPI in `docker/ms02-base`)
still behaves as the platform expects.

- `tests/`: library compatibility tests (run with `docker/ms02-base/run_library_tests.sh`; the known baseline of 42 failures
  and 1 collection error, caused by offline pretrained weights and a missing plugin, is documented in
  `docs/refactoring/test-comparison.md`).
- `examples/configs/model/`: model configuration files read by one of those tests.

Nothing in the platform imports these files. Our own tests are in `deploy/tests/`, `packages/*/tests/` and
`services/*/tests/`. The licence of this folder is the Apache License 2.0 of the repository (`LICENSE`); the attribution is in `NOTICE`.
