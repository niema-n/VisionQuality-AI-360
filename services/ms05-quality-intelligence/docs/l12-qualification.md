# L12 qualification and demonstration runbook

For the current introspection policy, private Prefect deployment and
chronological forecast, use the [L12 bis runbook](../../ms04-ml-lifecycle/docs/l12bis.md).

## Scope: QA stack versus principal instance

L12 is qualified on the isolated QA stack only. The principal MS07 instance
(`vq360-ms07-api-1`, port 8107) was not changed: it stays at the previous
migration, has no `vq360-ms05` audience and no `svc-ms05-analytics`
identity. Before promoting L12 there, restore a verified backup of the MS07
database and signing material, confirm rotation of the exposed credentials,
then apply migration `0004_quality_intelligence`. The QA test ran that
migration forward, back to `0003_inspection_review` and forward again with
existing sessions and an unchanged JWKS.

| | QA stack |
| --- | --- |
| Projects | `vq360-ms07-l11-qa`, `vq360-ms04-l11-qa`, `vq360-ms02-l11-qa`, `vq360-ms01-l11-qa`, `vq360-ms05-l12-qa` |
| Auth network and issuer | `vq360-l11-auth`, `http://127.0.0.1:8124` |
| Gateway | `https://127.0.0.1:8443` (CA in `evidence/ms01-l11/gateway/ca.pem`) |
| MS05 through the gateway | `https://127.0.0.1:8443/ms05/v1/...` |
| Prefect API | `http://127.0.0.1:4200/api` (loopback, unauthenticated) |
| Accounts | `l11-qa-quality` (manager), `l12-qa-ml` (reader), `l11-qa-operator`, `l11-qa-viewer` |
| Credentials | `evidence/ms01-l11/auth-secrets` (Git-ignored) |

## Start (after the L11 stack from `services/ms01-inspection/docs/l11-qualification.md`)

```sh
# MS07 uses the vq360-ms07-l12:runtime image through evidence/ms05-l12/auth-l12.yaml
export VQ360_AUTH_NETWORK=vq360-l11-auth MS05_ISSUER=http://127.0.0.1:8124
export MS05_SECRETS_DIR=$R/evidence/ms01-l11/auth-secrets MS05_SCHEDULE_SECONDS=0
export MS05_PERFORMANCE_WINDOW=25 MS05_BACKLOG_LIMIT=500    # QA volumes are small

# 1. MS07 with migration 0004 and the service identity (isolated QA database only).
python evidence/ms05-l12/migrate.py
# 2. MS01 with the analytics endpoint, then reload the gateway for the /ms05 route.
docker compose -p vq360-ms01-l11-qa -f services/ms01-inspection/compose.yaml -f evidence/ms01-l11/stack-network.yaml up -d --build inspections
docker restart vq360-ms01-l11-qa-gateway-1
# 3. MS05: API, worker and Prefect server.
docker compose -p vq360-ms05-l12-qa -f services/ms05-quality-intelligence/compose.yaml -f evidence/ms05-l12/ms05-network.yaml up -d --build --wait
```

Restart MS02 after an MS07 rollback test: the QA MS02 process answered
`registry_unavailable` until it was restarted. A plain MS07 restart does not
cause this.

## Demonstration

```sh
python evidence/ms05-l12/qualification.py security     # run each stage in the gateway network namespace
python evidence/ms05-l12/qualification.py data         # about 3 min: 180 synthetic inspections and reviews
python evidence/ms05-l12/qualification.py analyse      # Prefect run, KPIs, drift, degradation, alerts
```

Stages `source-down`, `source-up`, `prefect-down`, `prefect-up`, `persistence`
and `performance` follow the container stops and restarts described in the
report. The host Python cannot import `_ssl` on this workstation, so run the
script with `docker run --network container:vq360-ms01-l11-qa-gateway-1
--entrypoint python vq360-ms01:l12 ...` as in the L11 runbook.

## Evidence (`evidence/ms05-l12/`, Git-ignored)

`qualification.json` (65 checks), `migration.json`, `pytest-ms07.log`,
`build-*.log`. Synthetic scenarios:

| Scenario | Product | Expected | Observed |
| --- | --- | --- | --- |
| Brightness 70 to 190, humans agree with the model | `bottle` | visual drift alert, no predictive alert | as expected |
| Stable inputs, humans disagree with the model | `metal_nut` | predictive degradation alert, no visual drift alert | as expected |
| Contradicting labels | `screw` | report is diagnostic only, no predictive alert, no yield | as expected |

## Tests

| Suite | Result |
| --- | --- |
| MS05 `tests/` and ruff (`vq360-ms05:l12-test`) | 9 passed |
| MS01 `tests/` and ruff | 5 passed |
| MS07 PostgreSQL suite (isolated `ms07_test`) | 37 passed after regenerating both OpenAPI documents |
