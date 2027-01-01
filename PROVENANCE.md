# Provenance of this snapshot

VisionQuality AI 360 is an academic project developed by its author. This repository is a **delivery snapshot** of the
tracked files of the author's working repository at commit `26ec9699` (1120 files). The working repository, with the
complete history of the work, is kept by the author as the archive; this snapshot deliberately starts a new history and does
not claim, replace or rewrite it.

Third-party material (not original work of this project):
- **Anomalib** (Apache-2.0, Intel Corporation and contributors): used as the pinned PyPI dependency `anomalib==2.9.0`
  (`docker/ms02-base`). Its source is not embedded. Files derived from it are isolated in `third_party/anomalib/` with their
  copyright headers; see `NOTICE` and `third_party/anomalib/README.md`.
- Other libraries and datasets keep their own licences (`NOTICE`, `third-party-programs.txt`, `docs/l15c-source-qualification.md`).

Documentation paths use generic markers (`<repo>`, `<backups>`, `<clean-clone>`, `<temp>`): no personal folder or
e-mail is recorded.

Not included: images derived from MVTec AD (`docs/refactoring/l15c3c/overlays/*mvtec_ad*`, CC BY-NC-SA 4.0), datasets, model weights, MLflow/PostgreSQL data, Docker volumes, secrets, local state (`.vq360/`), experiment
evidence (`evidence/`, kept in the author's archive repository). Weights derived
from MVTec AD are not redistributable until MVTec confirms the terms (`docs/refactoring/models-and-redistribution.md`).
