# L11 qualification and demonstration runbook

## Scope: QA stack versus principal instance

| | QA stack (qualified) | Principal instance (not modified) |
| --- | --- | --- |
| Compose projects | `vq360-ms07-l11-qa`, `vq360-ms04-l11-qa`, `vq360-ms02-l11-qa`, `vq360-ms01-l11-qa` | `vq360-ms07` (`vq360-ms07-api-1`), `vq360-ms02-api-1`, `vq360-ms03-data-*` |
| Auth network | `vq360-l11-auth` | `vq360-auth-services` |
| MS07 issuer and port | `http://127.0.0.1:8124` | `http://127.0.0.1:8107` |
| MS07 migration | `0003_inspection_review` applied, rolled back and reapplied | still at the previous revision |
| Accounts | `l11-qa-*` created in the isolated database | untouched |
| Credentials | generated under `evidence/ms01-l11/auth-secrets` (Git-ignored) | exposed credentials are **not yet rotated** |
| Models | frozen L07 models read from `evidence/ms02-l09/models`, never retrained | same files |

L11 is qualified on the QA stack only. Moving it to the principal instance
requires a verified backup of the MS07 database and signing material, and
confirmation that the exposed credentials were rotated. Neither was done.

Since L12 the MS01 image is `vq360-ms01:l12` (`MS01_IMAGE` overrides it) and it carries the machine-only
analytics endpoint used by MS05. The L11 workflow behaviour is unchanged.

## Demonstration URLs (QA stack, loopback only)

| URL | Purpose |
| --- | --- |
| `https://127.0.0.1:8443/health/live` | Gateway health. Trust `evidence/ms01-l11/gateway/ca.pem`. |
| `https://127.0.0.1:8443/ms07/v1/auth/login` | Login. Pass `audience` as `vq360-ms01`, `vq360-ms02`, `vq360-ms03` or `vq360-ms04`. |
| `https://127.0.0.1:8443/ms01/v1/inspections` | Submit a PNG (`POST`) or list history (`GET`). |
| `https://127.0.0.1:8443/ms01/docs` | MS01 OpenAPI. |
| `https://127.0.0.1:8443/ms02/v1/models`, `/ms03/api/v1/datasets`, `/ms04/v1/models` | Shared-issuer checks. |
| `http://127.0.0.1:8124` / `:8125` / `:8126` | Direct MS07 / MS04 / MS02 ports, for diagnostics only. |
| `http://127.0.0.1:8002/` | Anomalib Studio. It is independent and was left untouched. |

## Start commands

Run from the repository root with a shell that exports these variables.
Replace `$R` with the absolute repository path.

```sh
export VQ360_AUTH_NETWORK=vq360-l11-auth
export MS07_SECRETS_DIR=$R/evidence/ms01-l11/auth-secrets VQ360_SESSION_SECRETS_DIR=$R/evidence/ms01-l11/auth-secrets
export MS07_ISSUER=http://127.0.0.1:8124 MS07_HOST_PORT=8124
export MS04_RUNTIME_IMAGE=vq360-ms04-l11:runtime MS04_ISSUER=$MS07_ISSUER MS04_HOST_PORT=8125 MS04_SECRETS_DIR=$MS07_SECRETS_DIR
export MS02_RUNTIME_IMAGE=vq360-ms02-l11:runtime MS02_HOST_PORT=8126 MS02_ISSUER=$MS07_ISSUER
export MS02_MODELS_DIR=$R/evidence/ms02-l09/models MS02_REGISTRY_SECRET_FILE=$MS07_SECRETS_DIR/ms02-registry
export MS01_SECRETS_DIR=$MS07_SECRETS_DIR MS01_ISSUER=$MS07_ISSUER MS01_QUALIFICATION=true
export MS01_EXCLUDED_HASHES=$R/evidence/ms01-l11/excluded-sha256.txt MS03_REPORTS_HOST_DIR=$R/evidence/ms03-l06/reports
export MS01_GATEWAY_CERT_DIR=$R/evidence/ms01-l11/gateway MS01_GATEWAY_PORT=8443

# 1. Authentication (public and authority listeners). The overlay selects the L11 image.
docker compose -p vq360-ms07-l11-qa -f services/ms07-authentication/compose.yaml -f evidence/ms01-l11/auth-new.yaml --profile authority up -d --no-build --wait api authority
# 2. Model registry, then vision with the registry overlay.
docker compose -p vq360-ms04-l11-qa -f services/ms04-ml-lifecycle/registry.compose.yaml up -d --no-build --wait api
docker compose -p vq360-ms02-l11-qa -f services/ms02-computer-vision/compose.yaml -f services/ms02-computer-vision/registry.compose.yaml up -d --no-build --wait api
# 3. Inspection workflow, MS03 read-only data API and TLS gateway.
docker compose -p vq360-ms01-l11-qa -f services/ms01-inspection/compose.yaml up -d --no-build --wait
```

The `qualification` source is enabled only because
`MS01_QUALIFICATION=true`. Leave it `false` for operational use.

Stop only this stack with `docker compose -p <project> ... down` for the four
projects. Never pass `-v`: the `vq360-ms01-l11-qa_inspections` and
`vq360-ms04-l11-qa_governance` volumes hold the demonstration history.

## Reproducing the qualification

`evidence/ms01-l11/qualification.py` (workflow, RBAC, resilience, latency)
and `hardening.py` (held-out exclusion, JWT tampering, concurrency) read the
same variables. The host Python on this workstation cannot import `_ssl`
because of an application-control policy, so run them in a container that
shares the gateway network namespace:

```sh
docker run --rm --network container:vq360-ms01-l11-qa-gateway-1 --entrypoint python \
  -v "$R/evidence/ms01-l11:/w/evidence/ms01-l11" -v "$R/datasets:/w/datasets:ro" \
  vq360-ms01:l11 /w/evidence/ms01-l11/hardening.py
```

## Heatmaps

MS02 returns `heatmap_png_base64`, `overlay_png_base64` and `mask_png_base64`
when called with `visuals=true`. Verified through the gateway
(`evidence/ms01-l11/heatmaps.json`): Bottle and Metal Nut return all three
PNGs, and Screw returns them as diagnostics only because it remains NO-GO.

MS01 calls MS02 with `visuals=false`. It persists the score, thresholds and
the normalized `geometry`, and it does not store or serve pixel maps. A user
who needs the heatmap in L11 must call MS02 directly with an `vq360-ms02`
token. An MS01 endpoint would have to re-run inference and verify that the
recorded model digest is still the deployed one. It is not part of L11.

## Test evidence

| Suite | Image | Result |
| --- | --- | --- |
| MS01 `tests/` and ruff | `vq360-ms01:l11` plus pytest, httpx, ruff | 4 passed, ruff clean |
| MS02 `tests/` | `vq360-ms02-l11:runtime` plus pytest | 25 passed, after the `ms02-vision` host fix |
| MS04 `tests/test_governance.py` | `vq360-ms04-l11:runtime` plus pytest | 3 passed |

MS04 `test_evaluation.py` and `test_tracking.py` need the L07 training stack
and are unaffected by this change.
