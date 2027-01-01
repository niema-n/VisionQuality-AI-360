# MS02 Computer Vision

MS02 serves the three checksum-pinned PatchCore candidates on CPU. Bottle and
Metal Nut are experimental. Screw is diagnostic only and always returns
`human_review_required` for either side of the frozen image threshold.

## Start the inference API

The optional `registry.compose.yaml` overlay enables MS04 resolution for
Bottle and Metal Nut. Configure the read-only service credential with
`MS02_REGISTRY_SECRET_FILE`. MS02 verifies exact versions and weights
against the frozen L07 catalogue. [Deployment and rollback runbook](../ms04-ml-lifecycle/docs/model-registry.md)

From the repository root, prepare the read-only model directory from the
qualified L07 artifacts. Verify the local Anomalib Studio CPU base image is
`sha256:14b69fa1621743d5a0b3844fae6a5d45b199c91cb0d4a9f1338b99bcc8ba7013`.
MS02 uses its Python and Anomalib runtime through a separate image and container.

```powershell
uv run --no-project python services/ms02-computer-vision/prepare_models.py
docker compose -f services/ms02-computer-vision/compose.yaml up -d --build --wait
```

The API binds to `127.0.0.1:8109`. The default issuer is
`http://127.0.0.1:8107`. JWKS uses the separate internal address
`http://ms07-auth:8000/.well-known/jwks.json` on `vq360-auth-services`.
The configured MS07 deployment must include the shared contract change for
`vq360-ms02`. Set `MS02_ISSUER`, `MS02_JWKS_URL` or `VQ360_AUTH_NETWORK`
to target an isolated deployment. Qualification used a separate issuer on
port 8117 with its own signing key, database and technical test identities.
[JWT contract](../ms07-authentication/docs/jwt-validation.md)

| Endpoint | Required permission | Result |
| --- | --- | --- |
| `GET /health/live` | Public | Process is serving requests. |
| `GET /health/ready` | Public | The frozen catalogue and all three approved artifacts have passed local verification. |
| `GET /v1/models` | `inspections:read` | Candidate identity, product, weight SHA-256, Gold version, L07 run, thresholds and availability. |
| `POST /v1/products/{product}/analyses` | `inspections:create` | Transient inference on one raw `image/png` request body. |

Use Bearer JWTs for the MS02 audience. Swagger is at `/docs`. An invalid
token returns `401`, insufficient permission `403`, an unknown product
`404`, exceeded limits `413`, unsupported media or mode `415`,
corrupt input `422` and an unavailable model or full analysis capacity `503`.
Responses expose stable error codes. The API accepts single-frame RGB and
8-bit grayscale PNGs of at most 8 MiB, 4,096 pixels per side and 4,194,304
pixels in total by default. The service consumes uploaded bytes in memory.
Local JWT verification permits the existing residual revocation window of
up to 300 seconds. Any future sensitive persistence requires authoritative
MS07 session verification under a dedicated MS02 contract.

`raw_score` is the original PatchCore anomaly score. `above_threshold`
uses the frozen strict `>` rule. The experimental decision for Bottle and
Metal Nut indicates an anomaly alert or its absence. `inference_ms`
includes bounded PNG validation, preprocessing and model lookup and inference.
`analysis_ms` also includes localization, geometry, and display encoding.
The default memory cache holds two models and evicts the least recently used
entry. Each load checks the artifact bytes before passing them to the existing
safe state-dictionary loader. Requests share a serialized inference path.

## Localization and downstream decisions

- Raw score maps are interpolated to the native dimensions using bilinear
  pixel-centre alignment. The PNG heatmap and overlay use per-image display
  scaling. The binary mask uses the native scores and the frozen L07 pixel
  threshold. That threshold is the 99.5th percentile from normal validation
  pixels and supports experimental segmentation only.
- The geometry uses 8-connected regions. Bounding boxes are
  `[x_min, y_min, x_max_exclusive, y_max_exclusive]` and centroids are
  `[x, y]` in native pixel coordinates. The response carries the exact region
  count, largest area and affected fraction. It returns up to 100 regions,
  largest first. Geometry is absent when no usable mask is available.
- `visuals=false` omits the three PNG encodings and keeps localization status
  and geometry. Otherwise the PNGs are inline base64 strings.
- Business severity is `undetermined`. The classification port defaults to
  `defect_type: unknown`. A future supervised dataset needs independent
  images of production lots, a defect taxonomy, reviewed annotations and
  disjoint groups for training, validation and test. The local MVTec AD
  official labels remain evaluation evidence.

See the [Screw remediation note](docs/screw-remediation.md). The L09 comparison
uses frozen, normal Gold validation inputs and is separate from the retrospective
L08 results. `tools/qualify_openvino.py` exports through Anomalib, using
OpenVINO CPU in FP32 and fixed absolute and relative tolerances of `1e-4`.
For parity it requires agreement for image decisions, raw scores and maps.
PyTorch remains the serving backend.

| Validation-normal cohort | Backend parity | Maximum absolute map difference |
| --- | --- | ---: |
| Bottle (42) | Decisions and scores agree within the locked criteria. Map parity failed. | 0.0002762 |
| Metal Nut (44) | Decisions, scores and maps meet the locked criteria on this cohort. | 0.0000166 |

The comparison times cover inference on already preprocessed tensors. They
characterize these two validation runs. Deployment and localization on
anomalous independent images still require separate qualification.

## CPU benchmark

MS02 consumes the published [Gold 1.0 contract](../ms03-data-engineering/docs/gold-consumption.md).
The Docker preflight mounts the DVC release record, Gold provenance, checksum
index and the train and validation Parquet files individually. It verifies the
canonical Gold identity, parent checksum, split counts, bytes and normal-label
assignments. It checks train/validation disjunction by image ID, relative
path, confirmed group, encoded SHA-256 and decoded-pixel SHA-256. Separation
from official test follows the original qualified Gold release.

The training container has no network. Its source mount contains only
`<category>/train/good`. A verification receipt identifies the exact mounts.
The worker uses only the preflight allowlist, verifies each encoded image hash
and checks decoded format, mode and dimensions. It fits on scientific train
and scores scientific validation after fitting. Anomalib receives a direct
training DataLoader with validation disabled in its trainer. It has no
datamodule that can create a split or independently calibrate a threshold.

## Frozen protocol

- Seed 42. Resize to 256 × 256 with Pillow bilinear resampling and convert
  to RGB. Grayscale uses three copies of the native channel before resizing.
- Baseline uses 16-bin normalized RGB channel histograms and 9-orientation
  HOG on luminance with 32 px cells, 2 × 2 cells per block and L2-Hys.
  Fit a StandardScaler on train descriptors and score the mean Euclidean
  distance to the five nearest train neighbours.
- PatchCore uses ResNet-18 layers 2 and 3, a 0.005 coreset ratio and one
  neighbour. PaDiM uses ResNet-18 layers 1, 2 and 3 with 32 features.
  Both use ImageNet mean and standard deviation and raw Anomalib scores.
  The permitted ResNet-18 backbone is the [TorchVision IMAGENET1K_V1 checkpoint](https://docs.pytorch.org/vision/stable/models/generated/torchvision.models.resnet18.html).
  The exact SHA-256 is in `benchmark/config.json`.
- Image alert threshold is the validation-normal 95th percentile with
  `higher` interpolation. Alert when the raw score is strictly higher.
  The two map-producing candidates also freeze the 99.5th percentile of
  pooled validation-normal pixels under the same decision rule.
- Validation false-alert rates are measured on the data used to calibrate.
  They describe this finite normal sample and do not estimate defect recall
  or out-of-sample performance. A single image changes the reported rate
  by about 2.4 points on Bottle, 2.3 on Metal Nut and 1.6 on Screw.
- Latencies are single-image CPU times after five warm-up calls and include
  PNG decoding, resizing and inference. Files are already in memory for the
  timing. Docker I/O, upload and reload are outside the latency measurement.
  Peak memory is the worker process's maximum RSS on Linux.
- Historic demonstration exposure travels with cohort receipts. Bottle has
  recorded exposure and Metal Nut and Screw retain `unknown`. Each candidate
  starts a new fit using approved training images and the listed backbone.

The qualified models are serialized with Joblib for the baseline and PyTorch
state dictionaries for Anomalib. Load only checksum-verified artifacts from a
trusted run. The worker reloads every model and compares all validation scores
and, where available, raw anomaly maps. See [MS04](../ms04-ml-lifecycle/README.md)
for startup, resource limits, resumption and the separate smoke experiment.
