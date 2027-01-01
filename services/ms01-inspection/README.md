# MS01 Inspection

MS01 keeps inspection images, inference results and human review history in a
SQLite volume with WAL. MS07 issues audience-bound JWTs for MS01, MS02, MS03
and MS04. MS01 submits images to MS02 using a dedicated machine identity and
validates the result against MS04. Bottle and Metal Nut record an experimental
model selection. Screw records a PatchCore diagnostic and always reports
`human_review_required`.

## Gateway and roles

The Nginx gateway binds to loopback on HTTPS port 8443. It accepts TLS 1.2
and 1.3, limits authentication requests, request size and concurrent
connections, and routes an explicit list of service paths. Verification of
the certificate and the host is expected. MS07's authority listener and the
machine-token endpoint are accessible on the service network.
[NGINX HTTPS configuration](https://nginx.org/en/docs/http/configuring_https_servers.html)

| Endpoint through the gateway | Role or permission |
| --- | --- |
| `POST /ms07/v1/auth/login` | Login for the requested audience. Use `vq360-ms01` for inspections. |
| `POST /ms01/v1/inspections?product=bottle&source=operational` | Human with `inspections:create`. Send raw PNG and an `Idempotency-Key`. |
| `GET /ms01/v1/inspections`, `GET /ms01/v1/inspections/{id}`, `GET /ms01/v1/inspections/{id}/image` | `inspections:read` and ownership, or inspection review permission. |
| `POST /ms01/v1/inspections/{id}/reviews` | Human with `inspections:review`. Reviewers must differ from submitters. |
| `GET /ms01/v1/active-learning/candidates?product=bottle` | Human with `inspections:review`. |
| `GET /ms01/v1/annotation-exports?product=bottle` | Human with `inspections:export`. |

Creation, review, candidate selection and export check the current MS07
session and permission over verified TLS. An authority outage gives `503`.
Ordinary inspection reads rely on the locally verified access token and its
remaining validity. MS02 or MS04 failure prevents new inspection persistence
and allows replay of a completed idempotency key. Reuse the original key for a
transport retry. An existing key with different input gives `409`.

The immutable inference result contains the input digest, original model
decision, score, thresholds, geometry, Gold version and DVC reference,
training and evaluation run IDs, artifact checksum, and exact registry
version. For experimental products the record includes the MS04 generation
observed during verification. Expired or mismatched selections give `503`.

Submit a human review or correction with `expected_revision`, `verdict`,
`reason` and optional `defect_type` and `regions`. Coordinates are
normalized `[left, top, right, bottom]` values in the original image.
The server appends the review and returns `409` for a stale revision.
Human corrections preserve the model result and the preceding human labels.

## Selection and export

The queue ranks up to 256 pending or unresolved inspections per product and
source. It scores normalized distance to the frozen decision threshold and
visual diversity against recent reviewed cases and selected peers. Exact
pixel digests and a thumbnail distance filter remove duplicates. The margin
is a ranking heuristic. A low or high margin never clears Screw's human
review requirement.

The JSON export includes the latest definitive human label per exact pixel
digest, annotation coordinates, source provenance, and an authenticated
image path. The default export source is `operational`. A separate
qualification store may enable `qualification` for synthetic inputs.
Conflicting duplicate annotations require human reconciliation in subsequent
data preparation. The inference workflow and the export perform no training.

Use `tools/exclusions.py` offline with the verified L08 receipts and read-only
test directories to generate the local exclusion file. It records the
original bytes and decoded pixel digests without copying test images into
MS01. MS01 rejects known images before inference and applies the file again
to queue and export results. This covers exact bytes and lossless PNG
re-encoding. Govern other derivative images through acquisition provenance.

## Deployment and qualification

Use the same auth network and issuer for the four services. Start MS07's
public and authority listeners, the MS04 registry and MS02 with its registry
overlay. The registry needs approved experimental selections for Bottle and
Metal Nut. MS03's gateway instance mounts the existing data and reports
read-only. Start MS01 and the gateway with this directory's Compose file.

Supply `MS01_SECRETS_DIR` with the authority CA and individual files for
`svc-ms01-workflow`, `svc-ms01-vision` and `svc-ms01-models`. The
identities require respectively `sessions:introspect:ms01` for
`vq360-ms07-ms01-introspection`, `inspections:create` for `vq360-ms02`,
and `models:read` for `vq360-ms04`. Supply `MS01_EXCLUDED_HASHES`,
`MS03_REPORTS_HOST_DIR`, and `MS01_GATEWAY_CERT_DIR` containing
`gateway.pem` and `gateway-key.pem` readable by UID 101.

Before changing the principal MS07 instance, confirm restoration from a
verified database and signing-material backup and confirm rotation of
exposed credentials. The isolated procedure upgrades from
`0002_model_deploy` to `0003_inspection_review`, verifies existing sessions,
then downgrades and re-upgrades against the same volume and issuer. Revert
to the prior image before provisioning the new authority identity, or use an
image that understands the new audience for a rollback after provisioning.
