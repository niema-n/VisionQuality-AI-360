# Provenance of this snapshot

VisionQuality AI 360 is an academic project developed by its author. This repository is a **delivery snapshot** of the
tracked files of the author's working repository. It was generated from commit `26ec9699` (1120 files) and then
synchronised with later development commits (each synchronisation commit names the development commit it comes from).
The working repository, with the complete history of the work, is kept by the author as the archive; this snapshot
deliberately starts a new history (only the author's snapshot commits) and does not claim, replace or rewrite it.

Origin of the project: the author's working repository started from a copy of the open-source Anomalib application
(Apache-2.0, Intel Corporation and contributors) and was then refactored into seven independent microservices. The
upstream history is therefore in the author's working repository and in the upstream project, **not in this
repository**. The contributions of this project are the seven services, the portal, the deployment and security tooling and
the documentation; they are described in `README.md` and `docs/technical/`.

Third-party material (not original work of this project):
- **Anomalib** (Apache-2.0, Intel Corporation and contributors): used only as the pinned PyPI dependency
  `anomalib==2.9.0` (`docker/ms02-base`). No Anomalib source file is embedded in this repository; the attribution is kept
  in `LICENSE` and `NOTICE`. Earlier reports in `docs/refactoring/` mention upstream-derived compatibility tests
  that existed in previous snapshots; they were removed from this snapshot.
- Other libraries and datasets keep their own licences (`NOTICE`, `docs/l15c-source-qualification.md`).

Documentation paths use generic markers (`<repo>`, `<backups>`, `<clean-clone>`, `<temp>`): no personal folder or
e-mail is recorded.

Not included: images derived from MVTec AD (`docs/refactoring/l15c3c/overlays/*mvtec_ad*`, CC BY-NC-SA 4.0), datasets, model weights, MLflow/PostgreSQL data, Docker volumes, secrets, local state (`.vq360/`), experiment
evidence (`evidence/`, kept in the author's archive repository). Weights derived
from MVTec AD are not redistributable until MVTec confirms the terms (`docs/refactoring/models-and-redistribution.md`).
