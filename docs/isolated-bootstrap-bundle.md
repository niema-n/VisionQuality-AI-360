# Isolated bootstrap bundle checkpoint

Checkpoint resumed from `5d03c18e` on 2026-12-21. This is a local restore bundle for continued isolated bootstrap work; it is not evidence that MS01–MS05 plus Studio start as a complete stack.

## Technical identities

Eight least-privilege service identities are provisioned in the isolated `vq360-l15b-verify` MS07 authority. Public and internal authority paths verified JWT signatures, issuer, audiences, permission scopes and TTLs for all eight. The non-secret identity map is in `docker/net4/technical-identities.json (copy of the L15 evidence manifest, which is not delivered)`; token-check receipts are in the ignored local `evidence/ms00-l15/isolated-bundle/identity-token-checks.json`.

Credential files and session CA material remain under `services/visionquality-frontend/deploy/.state/vq360-l15b-verify/`, with restrictive Windows ACLs. No values are recorded in Git. The Prefect bootstrap credential is also generated in this private state.

## Restore artifacts

- MS04 artifact store: 316 files, 411,783,667 bytes, copied from a read-only source mount into a new isolated Docker volume. Per-file SHA-256 records are in the ignored local `ms04-volume-manifest.json`.
- MS04 tracking DB: `PRAGMA quick_check=ok`, 1,630,208 bytes, SHA-256 `5299430df2c742226460567ea629c384226c4b742fe31c95995adeab9db071a1`.
- MS04 governance registry DB: `PRAGMA quick_check=ok`, 114,688 bytes, SHA-256 `74267bb9da51a2f3567139031de5913f0842e23654acc3393fb40b4860a7879e`.
- Frozen PatchCore files remain at `evidence/ms02-l09/models/`; frozen MS03 Gold releases remain under `evidence/ms03-l04/gold/` and `evidence/ms03-l06/gold/`. They were not modified or retrained.

The identity and artifact snapshot scripts are in `services/visionquality-frontend/deploy/`. Their local output manifest is intentionally not committed because it enumerates every artifact path; the concise hashes and verification result above are versioned here.

## Studio and full-stack gate

The isolated Studio override resolves to loopback port 8300 and only new data/log directories under the private state path, with privileged mode and device mappings removed. The attempt to start it did not create a container: Docker reported that all predefined address pools are fully subnetted. The repository Compose default also requested `anomalib-studio-cpu:latest`, while the local image is `anomalib-studio-cpu:baseline`; the override now points to the locally present `baseline` tag.

**Full isolated bootstrap: NO-GO.** Studio has not been healthchecked on fresh volumes, and MS01–MS05 have not been started as one fresh isolated stack. The Docker subnet allocation must be resolved, then the pinned images, networks, identities, secrets, artifact volumes, health checks, JWT and HTTPS must be exercised together. No existing primary MS07, QA service, frozen model or source artifact volume was changed.
