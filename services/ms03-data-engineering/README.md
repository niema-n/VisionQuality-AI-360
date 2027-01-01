# MS03 — Data Engineering Service

## What MS03 is

MS03 is a standalone microservice of the VisionQuality AI 360 monorepo. It audits image anomaly datasets, serves audit reports and publishes qualified versions with live session authorization.

| Service | Role | Status |
|---|---|---|
| MS01 | Inspection: history, human review, TLS gateway | operational (QA), see [MS01](../ms01-inspection/README.md) |
| MS02 | Computer Vision: CPU inference on checksum-pinned models | operational (QA), see [MS02](../ms02-computer-vision/README.md) |
| **MS03** | **Data Engineering** | **this service** |
| MS04 | ML Lifecycle: tracking and model registry | operational (QA), see [MS04](../ms04-ml-lifecycle/README.md) |
| MS05 | Quality Intelligence: KPIs, drift, alerts | operational (QA), see [MS05](../ms05-quality-intelligence/README.md) |
| MS06 | AI Assistant | JWT-protected multimodal consultations and source tracing |
| MS07 | Authentication | issues access tokens and publishes verification keys (port 8107) |

MS03 and MS07 share the [public access token contract](../ms07-authentication/docs/jwt-validation.md).
MS03 validates access tokens locally using the public JWKS. Each service has its own image and data.

**Version and audience.**
- Service version: `0.3.0`.
- Report schema: `1.1`.
- Written for the developers of the project.

## Architecture (light hexagonal)

```
src/ms03_data_engineering/
├── api/                 FastAPI adapter: app factory, routes, HTTP error mapping
├── application/         use cases: dataset_queries (read reports), audit_runner (run catalogued audit)
├── domain/              DatasetEntry, ReportKind, dataset-id rule, domain errors (no I/O)
├── infrastructure/      catalogue loader, report repository (file system), path confinement
├── configuration/       Settings (pydantic-settings, MS03_* variables)
├── schemas/             Pydantic contracts: catalogue file, API responses and reports
├── dataset_audit.py     audit engine (T2.1, hardened in T2.2); CLI kept as is
└── cli.py               `ms03-audit <dataset_id>`: catalogue-based audit job
config/                  catalog.json (authorised datasets) + per-dataset audit configuration
docs/openapi.json        committed API contract (checked by the tests)
tests/                   synthetic fixtures only (real images are never used or altered)
```

**Two processes, one image.**
- The **audit job** (`ms03-audit`) writes the reports to `MS03_REPORTS_ROOT/<dataset_id>/`.
- The **API** only reads those reports. It never recomputes an audit on request.
- Asynchronous audit endpoints are planned for a later phase.

**Datasets come only from the catalogue.**
- Datasets are identified by a catalogue identifier, such as `mvtec_ad-bottle`, which must match `^[a-z0-9][a-z0-9_-]{0,63}$`.
- A client can never supply a path.
- Every file access goes through `resolve_confined`, which rejects:
  - absolute paths, drive letters, `..`, backslashes and NUL characters;
  - symbolic links;
  - any path that escapes its root.

## Audit engine (`dataset_audit.py`)

Checks inherited from T2.1:
- inventory;
- full decode of every image;
- SHA-256 of files and of decoded pixels;
- duplicates;
- image ↔ mask pairing;
- mask validity and annotated-area ratio;
- demo traceability.

**Hardening added in T2.2.** Each rule below makes the audit FAIL, except where stated otherwise.

| Rule | Issue code |
|---|---|
| Pixel duplicate across train/test, even when the files differ | `duplicate_train_test_pixel` |
| Empty dataset | `empty_dataset` |
| Missing mandatory licence (`license_required`, default `true`) | `missing_license` |
| Split / defect type / train label outside the explicit configuration (`allowed_splits`, `allowed_defect_types`, `allowed_train_defect_types`) | `unexpected_split`, `unexpected_defect_type`, `unexpected_train_label` |
| Symbolic link or path resolved outside the root. The entry is not read. | `symlink_not_allowed`, `path_outside_root` |
| Demo file matching several dataset images (**warning**; nothing is marked as used) | `demo_match_ambiguous` |
| Demo file absent from the dataset (**warning**) | `demo_file_unmatched` |

**Demo-training traceability.** The `demo_training_status` column takes one of four values:
- `confirmed_used`: the image was matched to exactly one demo-training file;
- `confirmed_not_used`: only when the demo evidence was **fully** matched with no ambiguity;
- `ambiguous`: a demo file matched several images, including this one;
- `unknown`: no evidence was provided, or the evidence is incomplete.

**Schema 1.1 is an additive change.**
- New manifest column: `demo_training_status`, placed last.
- New checks and summary fields in the quality report.
- All T2.1 columns keep their names and positions.
- The API accepts reports with schema `1.0` and `1.1`.

## Dependencies (locked in `uv.lock`, 33 packages)

**Runtime:**
- FastAPI 0.167.0 and Starlette 1.10.0;
- Uvicorn 0.56.0;
- Pydantic 2.14.4 and pydantic-settings 2.16.4;
- Pillow 13.0.0;
- NumPy 2.5.5;
- pandas 3.1.2;
- PyArrow 26.0.1.

**Dev group:** pytest 9.2.0, HTTPX 0.29.0 and Ruff 0.17.7.

**Data tooling:** Pandera validates the manifests. The separate `dvc-tool` image provides DVC for local archival and recovery.

**Python 3.13.** It is the same minor version as the environment that produced the T2.1 reference outputs (3.13.15). Every dependency ships cp313 manylinux wheels, so the image build compiles nothing.

**Version policy.**
- `pyproject.toml` declares minimum versions only: the oldest APIs used.
- `uv.lock` pins exact versions and hashes.
- The Docker build uses `uv sync --frozen`.

To regenerate the lock, run `uv lock` with a Python 3.13 interpreter, then commit `uv.lock`.

## Configuration (environment variables)

| Variable | Default (image) | Role |
|---|---|---|
| `MS03_CONFIG_DIR` | `/app/config` | catalogue and audit configurations |
| `MS03_CATALOG_FILE` | `catalog.json` | catalogue file, relative to `MS03_CONFIG_DIR` |
| `MS03_DATASETS_ROOT` | `/data/datasets` | datasets, mounted **read-only** |
| `MS03_REPORTS_ROOT` | `/data/reports` | reports: read-only for the API, writable for the audit job |
| `MS03_EVIDENCE_ROOT` | unset | optional demo-training evidence (read-only) |
| `MS03_MAX_REPORT_BYTES` | `20971520` | maximum size of a report file |
| `MS03_LOG_LEVEL` | `info` | `critical`, `error`, `warning`, `info` or `debug` |
| `MS03_JWT_ISSUER` | `http://127.0.0.1:8107` | exact value of the expected `iss` claim |
| `MS03_JWKS_URL` | `http://127.0.0.1:8107/.well-known/jwks.json` | trusted JWKS URL. Compose uses `http://ms07-auth:8000/.well-known/jwks.json` |

The Compose host variables (`MS03_HOST_PORT`, `MS03_DATASETS_HOST_DIR`, `MS03_REPORTS_HOST_DIR`, `MS03_EVIDENCE_HOST_DIR`, `MS03_TEST_RESULTS_HOST_DIR` and `MS03_AUDIT_DATASET_ID`) are described in `.env.example`.

## Install and run (Docker, from the repository root)

Start the [MS07 Compose project](../ms07-authentication/README.md) first. Its API creates the internal
`vq360-auth-services` network. MS03 joins it to resolve the MS07 API as `ms07-auth`.

```powershell
Copy-Item services\ms03-data-engineering\.env.example services\ms03-data-engineering\.env   # then edit the placeholders
$c = "docker compose -f services/ms03-data-engineering/compose.yaml --env-file services/ms03-data-engineering/.env"
Invoke-Expression "$c build vq-data-engineering"                                  # image visionquality360-data-engineering:dev
Invoke-Expression "$c --profile audit run --rm vq-data-engineering-audit"         # writes the reports (exit 0 = PASS)
Invoke-Expression "$c up -d vq-data-engineering"                                  # API on http://127.0.0.1:8102
Invoke-Expression "$c down"                                                       # stop (removes only MS03 containers)
```

**Container hardening (all three services):**
- user `10001:10001`;
- root filesystem `read_only`;
- `cap_drop: ALL`;
- `no-new-privileges`;
- not privileged.

**API service:**
- `vq360-ms03-net` publishes the API on loopback at port `8102`.
- `vq360-auth-services` connects the two APIs. The MS07 database stays on `vq360-ms07_database`.

**Audit and test jobs:** `network_mode: none`.

**Resource limits:**
- API: 1 CPU and 256 MiB;
- audit and test jobs: 2 CPU and 1 GiB.

## Bronze and Silver pipeline

`ms03-pipeline <dataset_id> --output <directory>` consumes a completed, passing catalogue
audit from `MS03_REPORTS_ROOT/<dataset_id>`. Run `ms03-audit` first for new or changed source
data. With the existing Compose environment, build the runtime and run the offline job:

```powershell
Invoke-Expression "$c build vq-data-engineering"
Invoke-Expression "$c --profile pipeline run --rm --no-deps vq-data-engineering-pipeline"
```

The job mounts datasets and reports read-only. Set `MS03_PIPELINE_HOST_DIR` to a separate writable
directory. The default is `evidence/ms03-l03/output` at the repository root. All clients use the
existing read-only HTTP API. Publication is a CLI operation.

Each `<dataset_id>/<dataset_version>/` contains:

| Artifact | Contents |
| --- | --- |
| `bronze/manifest.parquet` | Audited image rows, original splits and labels, relative file references, hashes, image and mask metadata, and historical exposure fields |
| `bronze/files.parquet` | Inventory of every source file with kind, relative path, size and SHA-256 |
| `silver/manifest.parquet` | Validated typed rows, identical identities and provenance, typed nullable mask fields and preserved exposure fields |
| `provenance.json`, `quality.json`, `checksums.json` | Catalogue identity, license, audit input hashes, schema version, quality findings and deterministic artifact hashes |
| `publication.json` | Initial publication timestamp |

The version is SHA-256 over the catalogue provenance, configured audit rules and fingerprints
of the consumed audit outputs, including the pipeline schema version. With the locked writer
versions, equivalent inputs yield identical payload bytes. An output format change requires a
schema version increment. The pipeline checks the audit fingerprints and verifies the complete
source inventory and SHA-256 before and after building the bundle. Pandera checks schema `1.0`,
including types, required columns, canonical relative paths, uniqueness and exposure fields.
Relational checks reconcile images and masks with the file inventory and reuse the audit mask
decoder and validator to check dimensions and defect area.

Audit warnings are recorded in `quality.json` and permit publication. A blocking finding returns
exit `1` and structured diagnostics on stderr. The version is logically quarantined as a whole,
with the reported field and row reference available for investigation. Configuration and I/O
errors return `2`. A successful run returns `0` and reports `published` or `reused`.

The job stages both layers in a hidden sibling directory and publishes them with one directory
rename on the same filesystem. Interrupted runs can safely be retried. Leftover hidden staging
directories from process termination are outside the publication namespace. A rerun independently
rebuilds the payload and verifies the checksums of the published version. An integrity mismatch
blocks reuse, and a successful reuse preserves the original publication timestamp. Use a filesystem
with atomic directory renames for the output.

## Scientific splits, Gold and local DVC

`ms03-gold <dataset_id> --silver-root <directory> --silver-version <sha256> --output <directory>`
reads a qualified Bronze/Silver version and publishes a separate Gold release. The batch job
uses the authorised catalogue and read-only mounts. Docker Compose accepts the qualified Silver
root in `MS03_PIPELINE_HOST_DIR` and the full version in `MS03_SILVER_VERSION`:

```powershell
$env:MS03_SILVER_VERSION = "<full Silver version>"
Invoke-Expression "$c build vq-data-engineering"
Invoke-Expression "$c --profile gold run --rm --no-deps vq-data-engineering-gold"
```

Set `MS03_GOLD_HOST_DIR` for a separate writable output root. The seed defaults to `42` and the
validation target to `20` percent of the official train. Override them through
`MS03_SPLIT_SEED` / `MS03_VALIDATION_PERCENT`, or the CLI flags `--seed` / `--validation-percent`.
Gold writes versioned Parquet manifests for train, validation, official test and primary test,
with deterministic leakage, distribution, provenance and SHA-256 reports. The release version
includes the Silver checksum, the split configuration and the duplicate detection policy.
See the [scientific protocol](docs/scientific-protocol.md).

Each dataset has its own DVC registry directory under `tracking/`. It links the raw source,
the Bronze/Silver publication and Gold through three pointers and a release record. See the
[DVC tool instructions](dvc-tool/README.md) for the local remote and isolated restore and the
[Gold consumption contract](docs/gold-consumption.md) for MS02 and MS04.

## Run Metal Nut and Screw

The catalogue accepts `mvtec_ad-bottle`, `mvtec_ad-metal_nut`, and `mvtec_ad-screw`.
Mount their source directories as siblings under `MS03_DATASETS_HOST_DIR`.
Keep the official archives and extracted data outside Git. MVTec distributes the
images under CC BY-NC-SA 4.0. Preserve and consult the licence from each archive.
[Official MVTec AD dataset](https://www.mvtec.com/research-teaching/datasets/mvtec-ad)

| Category archive | Compressed bytes | Expected images | Expected masks |
| --- | ---: | ---: | ---: |
| `metal_nut.tar.xz` | 165414484 | 335 | 93 |
| `screw.tar.xz` | 195344332 | 480 | 119 |

For each category, use the individual archive URL and pinned SHA-256 in
[`config/catalog.json`](config/catalog.json). Allow space for both archive files,
extracted files, the local DVC remote and restore, and MinIO storage. The
following commands install verified archives from `$archives` in a pre-existing
source root `$datasets`. The importer checks the archive size and SHA-256,
confines member paths, rejects links and installs into a new category directory.

```powershell
uv run --no-project python services/ms03-data-engineering/docker/extract-mvtec-category.py metal_nut "$archives/metal_nut.tar.xz" $datasets
uv run --no-project python services/ms03-data-engineering/docker/extract-mvtec-category.py screw "$archives/screw.tar.xz" $datasets
```

In the existing Compose setup, set `MS03_DATASETS_HOST_DIR` to the common
source root. For each dataset, set `MS03_AUDIT_DATASET_ID`, then run the audit
and pipeline profiles. Use the returned Silver version in `MS03_SILVER_VERSION`
for the Gold profile. Keep output roots separate from the source. Register the
release in DVC and verify an isolated restore before publishing its full Gold
version through the HTTPS publication route or trusted local CLI.

## Persisted catalogue and object storage

`compose.persistence.yaml` starts the separate `vq360-ms03-data` project. PostgreSQL
and MinIO have separate private networks and named volumes. The API listens on
`127.0.0.1:8113` by default and reaches MS07 on the existing JWT public-key network.
The existing MS03 project on port `8102` can keep serving its file-backed API.

```powershell
uv run --no-project python services/ms03-data-engineering/docker/init-secrets.py
$p = @('-f','services/ms03-data-engineering/compose.persistence.yaml','--env-file','services/ms03-data-engineering/.env')
docker compose @p build api object-storage
docker compose @p up -d --wait
docker compose @p run --rm --no-deps migrate ms03-persistence check
docker compose @p --profile jobs run --rm --no-deps job ms03-persistence publish mvtec_ad-bottle <gold-version>
docker compose @p --profile jobs run --rm --no-deps job ms03-persistence restore <operation-id> --output /restored/bottle
```

Use the full Gold version from the DVC release record. Configure the qualified local
release roots with `MS03_PIPELINE_HOST_DIR` and `MS03_GOLD_HOST_DIR`. The defaults
point to the L03 and L04 qualification directories. The restore destination lives in
`MS03_RESTORE_HOST_DIR`, with a default under `evidence/ms03-l05/restored`.
The secrets generator preserves existing credentials and writes only to the ignored
`.secrets/l05` directory. On Linux with file-backed Compose secrets, grant read access
to the matching container UIDs for their mounted files: `999` for PostgreSQL and
`10001` for MS03 and MinIO. The API receives only the dedicated database application's
credential. The publisher receives the database and limited S3 application's credentials.

The PostgreSQL catalogue uses a dedicated `ms03` database and non-superuser role.
The `migrate` service applies Alembic before the API starts. Tables record product
categories, datasets, immutable parent/child versions, publications, SHA-256 objects
and relative references, quality summaries, operations and transition events.
Parquet continues to contain the scientific manifests. The timed local publication
metadata from L03 and L04 stays in their original bundles and DVC archive.

MinIO Community is built from the pinned upstream server and client commits recorded
in `docker/minio/Dockerfile`. The runtime image includes both upstream license files
(AGPL-3.0). Qualification used PostgreSQL 17.12 from the official 17 Bookworm
image, SQLAlchemy and Alembic under MIT, psycopg under LGPL-3.0-only, and Boto3
and Botocore under Apache-2.0. The
bucket is private. Its application policy grants GET and PUT on the `sha256/` prefix.
The object client uses conditional PUT, a SHA-256 upload checksum and streamed
SHA-256 readback. The object key comes from the bytes, and the catalogue stores the
logical relative path separately. [MinIO source release](https://github.com/minio/minio/releases/tag/RELEASE.2025-10-15T17-29-55Z)

### Publication and recovery

The CLI accepts a catalogue identifier and a qualified Gold version. It verifies
Bronze/Silver lineage, Gold references and the raw inventory from read-only mounts.
It commits the object plan and operation in PostgreSQL before uploading. A per-dataset
PostgreSQL advisory lock serializes jobs. Once all objects have been read back and
verified, one PostgreSQL transaction exposes all new ready publications and records
the terminal event.

The PostgreSQL and MinIO steps are separate. A handled transfer failure records
`failed`. Abrupt termination or PostgreSQL loss can leave `transferring`. Re-run
the same publication command to reconcile the committed plan. It reuses verified
objects, transfers missing objects and refuses conflicting bytes. Partial uploads
remain linked to the pending plan and are retained for recovery. The publisher
performs no garbage collection. Recovery tests cover process termination, database
and object storage outages, and explicit restarts of the new stack.

### Read API and session boundary

The catalogue endpoints all require the existing MS03 JWT audience and `datasets:read`.
The original file-backed endpoints keep their existing contracts. The public
`/health/ready` continues to describe file-backed readiness. A catalogue read returns
`503` if PostgreSQL is unavailable or unconfigured.

| Method and path | Result |
| --- | --- |
| `GET /api/v1/catalogue` | Paginated catalogue entries |
| `GET /api/v1/catalogue/{dataset_id}/versions` | Versions with ready publications and their parent version |
| `GET /api/v1/catalogue/{dataset_id}/versions/{version}/publications` | Ready layers, reference counts and quality summaries |
| `GET /api/v1/operations/{operation_id}` | Durable operation state and recent transitions |

### Publication over HTTPS

Enable the [MS07 session authority](../ms07-authentication/README.md#autorité-de-session-pour-ms03)
and provision its dedicated service identity before starting the publisher.
The `publication` profile listens on `https://127.0.0.1:8114` by default. It
trusts the configured CA and uses the private `ms07-authority` hostname for JWKS
and introspection over TLS. The JWT issuer remains independently configured.

```powershell
docker compose -f services/ms03-data-engineering/compose.persistence.yaml build api
docker compose -f services/ms03-data-engineering/compose.persistence.yaml --profile publication up -d --no-build publisher
```

`POST /api/v1/catalogue/{dataset_id}/versions/{version}/publications` accepts a
catalogue dataset identifier and the full qualified Gold version in the path.
Use a human Bearer token for `vq360-ms03` with `datasets:write`. The request
takes no body. Use the CA certificate to verify the server when calling this
route. The original HTTP listeners serve reads and deny publication.

The request runs the L05 transfer and verification synchronously and returns
`200` with the deterministic operation identifier once ready. Allow enough
time at the client and any ingress for the transfer and verification. A
concurrent transfer holding the dataset lock returns `409`. The same request
with an active authorized session can reconcile interrupted work, using the
same operation identifier and reusing verified objects. The local CLI remains
available for trusted local operators.

MS03 requests an uncached decision before accepting the operation and again
under the PostgreSQL advisory lock immediately before the ready transaction.
An expired or revoked session returns `401`, missing current permission returns
`403`, and an unavailable or invalid authority response returns `503`. A denial
at finalization leaves a new release unready, with the durable event
`authorization_interrupted`. The user JWT exists only in the request process.
The residual race spans the last MS07 decision through the PostgreSQL commit.
A revocation committed in MS07 within that interval can race the commit, and
database delays can lengthen the interval. Previously ready releases retain their state.

The [MinIO Community repository](https://github.com/minio/minio) is archived.
The pinned build remains suitable for this local qualification. Continued
production use carries the risk of missing upstream security fixes.

## API contract (v1)

| Method and path | 200 response | Errors |
|---|---|---|
| `GET /health/live` | `{"status":"alive"}` | — |
| `GET /health/ready` | `Readiness` (catalogue loaded, datasets and reports roots readable) | 503 `Readiness` |
| `GET /api/v1/info` | `ServiceInfo` | 401, 403 |
| `GET /api/v1/datasets` | `DatasetList`, with report availability for each dataset | 401, 403 |
| `GET /api/v1/datasets/{dataset_id}/profile` | `DatasetProfile` | 401, 403, 404, 422, 500 |
| `GET /api/v1/datasets/{dataset_id}/quality` | `QualityReport` | 401, 403, 404, 422, 500 |

For the four business routes, request audience `vq360-ms03` when logging in to MS07 and provide the
access token as `Authorization: Bearer …`. The principal needs `datasets:read`. For example,
`data_engineer` has this permission, and a technical identity can receive it explicitly. For Swagger,
open `http://127.0.0.1:8102/docs` and paste the access token into **Authorize**. Healthchecks are public.

The JWKS cache keeps up to 16 public keys for at most 60 seconds, reads at most 32 KiB per response,
uses a 2-second socket timeout and attempts at most one refresh per 5 seconds. A missing or unknown
key triggers a lookup subject to that limit. A JWKS outage allows a known key to finish its cache
lifetime. Once the cache expires, business requests fail closed with `401` until a fetch succeeds.
The issuer and JWKS URL come from configuration. JWKS requests use the configured endpoint directly.

Read requests accept an already issued token until `exp`, even if MS07 has since revoked its session.
The residual window for reads is at most 300 seconds. The
[MS07 contract](../ms07-authentication/docs/jwt-validation.md) describes the live check for publication.

**Error responses** all use the same body: `{"error": {"code", "message", "dataset_id"}}`.

| Status | Codes |
|---|---|
| 401 | `unauthenticated`, with `WWW-Authenticate: Bearer` |
| 403 | `forbidden` |
| 404 | `dataset_not_found`, `report_not_found` (run the audit first), `not_found` |
| 405 | `method_not_allowed` |
| 409 | `conflict` (publication in progress or immutable metadata conflict) |
| 422 | `invalid_request` (malformed identifier), `invalid_publication` (release validation failed) |
| 500 | `report_unreadable`: invalid JSON, unsupported schema, report belonging to another dataset, or schema violation |
| 503 | `unavailable` (publication storage or authority unavailable) |

**The full contract** is in `docs/openapi.json`. To regenerate it, run inside the test image:

```powershell
docker run --rm -v "${PWD}/services/ms03-data-engineering/docs:/out" --entrypoint python visionquality360-data-engineering:test `
  -c "import json; from ms03_data_engineering.api.app import create_app; from ms03_data_engineering.configuration.settings import Settings; json.dump(create_app(Settings(_env_file=None)).openapi(), open('/out/openapi.json','w'), indent=2)"
```

## Tests

```powershell
Invoke-Expression "$c --profile test build vq-data-engineering-tests"
Invoke-Expression "$c --profile test run --rm vq-data-engineering-tests"          # JUnit -> MS03_TEST_RESULTS_HOST_DIR
docker run --rm --network none -v "${PWD}:/repo:ro" -w /repo/services/ms03-data-engineering --entrypoint ruff visionquality360-data-engineering:test check --no-cache src tests
```

| Test file | What it covers |
|---|---|
| `test_dataset_audit.py` | the 20 historical T2.1 tests (unchanged) |
| `test_audit_hardening.py` | the T2.2 negative tests |
| `test_config.py` | settings, catalogue and shipped configurations |
| `test_paths.py` | path confinement |
| `test_api.py` | secured endpoints, signed token fixtures, HTTP errors, traversal attempts, OpenAPI and the CLI |
| `test_jwks.py` | bounded refresh, key rotation, outage handling and cache expiry |
| `test_pipeline.py` | negative manifest checks, source integrity, atomic publication, retry and exposure preservation |
| `test_gold.py` | official splits, decoded and perceptual duplicate conflicts, exposure filtering, invalid Silver and interrupted publication |

## Known limits

- The audit runs only through the CLI or Compose job. There are no asynchronous audit endpoints yet.
- The catalogue is static (`config/catalog.json`). Changing it requires restarting the API.
- Gold screens for aligned near-copies under the fixed scientific protocol. Substantial crops, rotations or re-encodings can escape that screening. Mask checks cover geometry, binary encoding and area. The semantic quality of annotations requires review.
- Symlink tests are skipped on platforms where links cannot be created, such as Windows without privileges. They run in the Linux container.
- Documentation still to write: the T1.10 documents (target architecture) are **absent** from the repository. They are not integrated here and must be produced separately.
