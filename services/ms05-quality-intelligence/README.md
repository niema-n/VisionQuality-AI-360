# MS05 Quality Intelligence

MS05 turns the inspection history of MS01 into industrial KPIs, statistical
drift reports, predictive-agreement reports and persistent quality alerts.
It reads anonymous facts only (no image, no operator identity) and never
retrains, promotes, rolls back or deploys a model. Every alert carries
`automatic_action: "none"`.

## Two different questions

| Question | Source | Report | Alert |
| --- | --- | --- | --- |
| Did the inputs or scores change? | Visual descriptors, score ratio, model decision | Evidently data drift | `data_drift` |
| Is the model still right? | Definitive human verdicts from MS01 reviews | Predictive agreement | `predictive_degradation` |

Drift is a statistical shift between a frozen baseline and recent
inspections. It can exist while predictions stay correct, and predictions
can degrade without any measurable drift. MS05 therefore never derives one
from the other. A drift alert states when the model version changed between
the two windows, because a deployment can explain a score shift.

## Data path

1. MS01 exposes `GET /v1/analytics/records`, reachable only on the service
   network by `svc-ms05-analytics` (`inspections:analytics`, audience
   `vq360-ms01`). The gateway does not route it. Humans receive `403`.
   Records are paged by last human update, so a new review is re-ingested.
2. The MS05 worker caches the facts in SQLite (WAL). KPIs, drift and alerts are
   computed from that cache, so an MS01 outage leaves reports available and
   raises `source_unavailable`.

Visual features come from MS01's stored 8x8 thumbnail: `brightness`,
`contrast`, `red`, `green`, `blue`. Score features are `raw_score` and
`score_ratio` (score divided by the frozen image threshold). The decision
feature is the model's `above_threshold` outcome.

## API (through the gateway at `/ms05`)

| Endpoint | Permission |
| --- | --- |
| `GET /v1/kpis`, `/v1/kpis/history`, `/v1/drift-reports`, `/v1/performance-reports`, `/v1/alerts`, `/v1/baselines`, `/v1/runs`, `/v1/runs/{id}`, `/v1/sources/status`, `/v1/forecasts` | `quality:read` (`admin`, `quality_manager`, `ml_engineer`) |
| `POST /v1/baselines`, `POST /v1/runs`, `POST /v1/alerts/{id}/acknowledgements` | `quality:manage` (`admin`, `quality_manager`) |

Tokens use audience `vq360-ms05` and must belong to a human. Reads use local
JWT verification against MS07's JWKS and have a residual window of at most
300 s after revocation. Writes recheck the live human session over TLS and
fail closed with `401` after revocation, `403` if permission was removed,
or `503` if the authority is unavailable. The check runs inside the write
transaction before mutation. Revocation and local commit remain distinct
transactions.

## KPIs

Per product and source over `window_hours`: inspections, throughput, model
flagged rate, first-pass yield (model view), human review required rate,
review coverage, human-confirmed defect rate with a Wilson 95% interval,
defects per million reviewed, pending and unresolved reviews, oldest pending
age, median review latency, inference p50 and p95, and a defect-type Pareto.
Human rates describe reviewed inspections only. Active learning selects
uncertain cases, so the reviewed sample is not random. Screw is a predictive
NO-GO: it never gets a first-pass yield.

## Baselines and drift

`POST /v1/baselines {product, source, limit, created_after}` freezes the most
recent `limit` ingested records created after `created_after`. Start a run
first so the records are ingested. The current window is the newest
`MS05_DRIFT_WINDOW` records created after the baseline. Fewer than
`MS05_DRIFT_MINIMUM` records on either side gives `insufficient_data` and no
alert.

Evidently 0.7 compares three families separately (`visual`, `score`,
`decision`) with the two-sample Kolmogorov-Smirnov test for numeric
columns and the z-test for the decision column, at `MS05_DRIFT_P_VALUE`. A
family drifts when its drifted-column share reaches `MS05_DRIFT_SHARE`.
Severity is `critical` at 80% or more.

## Predictive agreement

From reviewed inspections with a `defect` or `normal` verdict, MS05 builds a
confusion matrix (precision, recall, F1, accuracy, false-positive and
false-negative rates) for the newest `MS05_PERFORMANCE_WINDOW` reviews and
the window before it. It reports degradation when the upper Wilson bound of
accuracy is below `MS05_ACCURACY_FLOOR`, or when accuracy dropped by more
than ten points with a two-proportion test below 0.05. Screw reports stay
`diagnostic_only` and never raise a predictive alert.

## Alerts

Kinds: `data_drift`, `predictive_degradation`, `review_backlog` and
`source_unavailable`. An active condition has one alert, refreshed on every
run (`occurrences`). A manager acknowledges it once. An alert resolves
only when its rule reaches a conclusion without firing. The database keeps
open, acknowledged and resolved alerts across restarts.

## Orchestration

`POST /v1/runs` queues a run (`202`). The worker executes the Prefect flow
`ms05-quality-cycle`: synchronise MS01, KPIs, drift, performance, alerts. The
sync task retries twice. If MS01 stays unavailable the flow continues on the
cache. Only one run is queued or running at a time (`409` otherwise). The
worker also queues a scheduled run every `MS05_SCHEDULE_SECONDS` (0
disables). A dedicated Prefect server container records flow and task runs.
The worker reaches `http://prefect:4200/api` over the private orchestration
network with HTTP Basic authentication from a mounted file. The UI is
disabled and the port has no host binding. If Prefect goes down, runs end
`failed` and the API keeps serving cached reports.

## Experimental quality forecast

`GET /v1/forecasts?product=<code>` uses definitive human verdicts grouped by
UTC day. With sufficient history it evaluates a three-observation moving
average against persistence on the chronologically held-out final quarter.
Days need at least three definitive reviews and the series needs at least
eight observed days. The horizon is the next observed day. Reviewed cases
may reflect sampling bias. `simulate=true` explicitly uses a fixed synthetic
series. Qualification data is labelled as simulation in responses.

## Deployment

MS05 needs the shared auth network, MS07 with migration
`0004_quality_intelligence`, MS01 with the analytics endpoint and the
`ms01-inspection` network alias, and `svc-ms05-analytics` provisioned with
`ms07 provision-service svc-ms05-analytics --secret-file /dev/stdin
--audience vq360-ms01 --scope inspections:analytics`. Mount that secret
through `MS05_SECRETS_DIR` alongside `ca.pem`, `svc-ms05-quality`, and the
single-line `prefect-auth` file in `username:password` format. Provision the
authority identity on the isolated MS07 with `ms07 provision-service
svc-ms05-quality --secret-file /dev/stdin --audience
vq360-ms07-ms05-introspection --scope sessions:introspect:ms05`. The authentication
authority must serve `/v1/internal/quality-introspection` on its internal TLS
listener. See [the L12 bis runbook](../ms04-ml-lifecycle/docs/l12bis.md).

| Variable | Default |
| --- | --- |
| `MS05_ISSUER` | `http://127.0.0.1:8107` |
| `MS05_SCHEDULE_SECONDS` | `600` |
| `MS05_DRIFT_MINIMUM`, `MS05_DRIFT_WINDOW` | `30`, `200` |
| `MS05_DRIFT_SHARE`, `MS05_DRIFT_P_VALUE` | `0.5`, `0.05` |
| `MS05_PERFORMANCE_WINDOW`, `MS05_PERFORMANCE_MINIMUM` | `50`, `20` |
| `MS05_ACCURACY_FLOOR` | `0.80` |
| `MS05_BACKLOG_LIMIT`, `MS05_BACKLOG_HOURS` | `50`, `72` |

Run the tests with
`docker build --target test --build-context jwt-contract=../../packages/vq360-jwt-contract -t vq360-ms05:l12-test .`
then `docker run --rm vq360-ms05:l12-test`.
