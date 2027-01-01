# MS04 registry and experimental deployments

MLflow 3.18.1 stores the nine versions linked to L07 training and L08
evaluation. Version tags capture the exact run, weight SHA-256, Gold and DVC
references, preprocessing, thresholds and scientific evidence. The
`candidate` alias serves the catalogue. SQLite in the MS04 governance volume
holds approval decisions and deployment history. Resolution uses approved
model IDs and exact registry versions.

## Governance and endpoints

Use a JWT for `vq360-ms04`. Public probes are `/health/live` and
`/health/ready`. The API contract is served at `/openapi.json`.

| Endpoint | Permission | Behavior |
| --- | --- | --- |
| `GET /v1/models`, `GET /v1/models/{id}`, `GET /v1/models/{id}/events` | `models:read` | Inventory, provenance, metrics and governance history. IDs are L07 run IDs. |
| `POST /v1/models/{id}/approvals` | Human quality manager with `models:publish` | Approves a candidate for the specified environment and records a reason. |
| `POST /v1/models/{id}/retirements` | Human with `models:publish` | Withdraws a version and clears any active selection. |
| `GET /v1/deployments/{environment}/{product}` | `models:read` | Selection and rollback generations. |
| `POST /v1/deployments/{environment}/{product}` | Human with `models:deploy` | Selects an approved version by ID, expected generation and reason. |
| `POST /v1/deployments/{environment}/{product}/rollbacks` | Human with `models:deploy` | Selects a previous deployment that is still eligible. |
| `GET /v1/resolution/{environment}/{product}`, `GET /v1/models/{id}/weights` | `models:read` | Resolves the selection and serves eligible weights with SHA-256 and version headers. |

Enrollment records `REGISTERED → EVALUATED`. Bottle and Metal Nut PatchCore
then reach `CANDIDATE`. Human approval moves a candidate to `APPROVED`.
A separate human deployer moves the selected version to `DEPLOYED`.
Replacement returns the previous version to `APPROVED`. `RETIRED` is terminal.
The qualification flag designates Bottle PaDiM as a fixture. Use a dedicated
Compose project and governance volume for that flag.

Production requires independent confirmation, validated business criteria and
human approval. L10 contains no qualifying confirmation. The indicative targets
are AUROC ≥ 0.90, recall ≥ 0.90, FPR ≤ 0.10 and P95 ≤ 2 s. Bottle PatchCore
has 10.5% primary FPR. Metal Nut PatchCore awaits independent confirmation.
Screw PatchCore has 55.5% official recall and requires human review. Pixel
thresholds derive from the L07 99.5th percentile of normal Gold validation pixels.

## Start and roll back

Start the tracking Compose project with its existing volumes. Set the issuer
and auth network for MS04. Provide a mounted CA and the dedicated
`ms04-introspection` credential in `MS04_SECRETS_DIR`.

```powershell
docker compose -f services/ms04-ml-lifecycle/registry.compose.yaml build api
docker compose -f services/ms04-ml-lifecycle/registry.compose.yaml --profile enrollment run --rm enrollment
docker compose -f services/ms04-ml-lifecycle/registry.compose.yaml up -d --no-build --wait api
```

Re-run enrollment after an interrupted registration. Enrollment matches the
verified training run and exact source in MLflow. New deployments require an
accessible verified artifact. Every mutation checks the human session and
permission through MS07 TLS inside the write transaction. Revocation can occur
between the last session check and the database commit.

For rollback, read the history, choose an earlier eligible model ID, then
submit it with the current generation to the rollback endpoint. A concurrent
write returns `409`. Check the returned version and SHA-256 in MS02. MS02 can
retain an already loaded, authorized model when activation fails. A network
outage allows at most 30 seconds since the last verified authorization.
Cold startup requires live resolution and a valid artifact. Screw uses its
local diagnostic path.

## Upgrade MS07

Rehearse in an isolated PostgreSQL deployment. Retain the current image, take
a restorable PostgreSQL backup and preserve the existing signing material and
issuer. Apply `0002_model_deploy` with the updated image to the same database.
Verify a pre-existing session and refresh, the JWKS fingerprint and the
`vq360-ms02` audience before changing MS02 configuration.

Before provisioning the MS04 authority identity, the rollback procedure is
to stop the new authority listener, downgrade Alembic to `0001_auth` with
the updated image and resume the previous image with the retained volumes
and issuer. After provisioning, use a rollback image that understands the
new machine audience or an approved database recovery procedure.

[MLflow Model Registry](https://www.mlflow.org/docs/latest/registry/)
