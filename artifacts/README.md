# Artifacts

`manifest.json` lists every artifact a deployment can use, with its SHA-256, size, purpose and redistribution status.

- `excluded-sha256.txt` (tracked): digests of evaluation images, no image data.
- Everything else is **not distributed by this repository** (rights not established for the MVTec-derived weights and
  registry data). The owner delivers them privately; place them here with the paths of the manifest, or give the folder
  to `python deploy/vq360.py artifacts import <folder>`. Each file is verified before use; a corrupted or missing file
  stops the real-inference profiles with an explicit message.
- Without them the platform (authentication, portal, gateway, RBAC) can still start with `--allow-missing-artifacts`;
  inference, model registry and anomaly detection are then reported as unavailable.
- The assistant model is fetched by Ollama and checked against the digest of the manifest (`python deploy/vq360.py ollama`).
