# MS04 local experiment tracking

See the [L10 registry and rollback runbook](docs/model-registry.md) for
governance, model resolution and the isolated MS07 upgrade procedure.

MLflow 3.18.1 runs in its own Docker Compose project. The server binds to
`127.0.0.1:5504`. A persistent SQLite database records experiments and a
separate local volume stores artifacts through the MLflow proxy. Job
execution is disabled for this tracking-only deployment. The Compose
configuration restricts allowed hosts and keeps the UI on loopback.

From the repository root, prepare the three qualified Gold releases and source
categories following the [Gold contract](../ms03-data-engineering/docs/gold-consumption.md).
Put the approved ResNet-18 weights at
`evidence/ms04-l07/weights/resnet18-f37072fd.pth` or pass `--weights`.
The [TorchVision model page](https://docs.pytorch.org/vision/stable/models/generated/torchvision.models.resnet18.html)
identifies the weight variant. The official file URL is
`https://download.pytorch.org/models/resnet18-f37072fd.pth`. The controller
rejects a SHA-256 mismatch. The workers reuse the local Anomalib Studio CPU
image by immutable image ID and run independently of the Studio service.

```powershell
docker compose -f services/ms04-ml-lifecycle/compose.yaml up -d --build --wait
uv run --no-project python services/ms04-ml-lifecycle/benchmark.py --smoke --product bottle
uv run --no-project python services/ms04-ml-lifecycle/benchmark.py
```

The last command processes baseline, PatchCore and PaDiM in that order across
the three products. It limits a worker to 4 CPU threads, 8 GiB RAM including
the swap limit and 60 minutes. The smoke experiment uses eight fit and four
validation rows per candidate. Model comparisons and the frozen manifest
include only the nine complete runs. Use `--product` and `--model` to select
subsets, `--preflight-only` to check Gold, and repeated `--gold` options for
alternate release roots. The default output is `evidence/ms04-l07/`.

The local receipt records the MLflow ID before starting a worker. The
controller reuses a finished run after checking its local hashes. If a worker
completed before tracking finished, the next invocation uploads the completed
result to the same run. Failed and interrupted attempts retain their status
and can be retried. Preserve the receipt directory and the two tracking
volumes to resume across restarts. Each run records the Git revision at
launch and a fingerprint of the actual executable sources and settings.
Outputs include the model bytes, validation scores, calibration, cohort and
mount receipts, environment and checksum manifest.

For a future backend move, preserve experiment and run identifiers as well
as artifact URI ownership. Verify a restored SQLite copy and a backup of the
artifact volume before migrating the tracking database to PostgreSQL and
the proxied storage to a private MinIO bucket. Recheck artifact hashes
through the new endpoint. Registry and promotion are outside this lot.
See [MLflow backend stores](https://mlflow.org/docs/latest/tracking/backend-stores/).

## EfficientAD feasibility

EfficientAD in the installed Anomalib build requires a pretrained teacher,
Imagenette auxiliary images and a training batch of one. The teacher and
auxiliary archive were absent from the scoped local inputs. The configured
full Imagenette archive advertises 1,557,161,267 bytes. Approval of the
auxiliary images is separate from the implementation license.
The CPU benchmark therefore qualifies the three required candidates. The
EfficientAD pilot is deferred pending approved local auxiliary data and teacher
weights. See the [Anomalib EfficientAD documentation](https://anomalib.readthedocs.io/en/latest/markdown/guides/reference/models/image/efficient_ad.html).
[Official Imagenette distribution](https://github.com/fastai/imagenette)

## Frozen evaluation

The [L08 evaluation protocol](docs/l08-evaluation.md) uses the nine qualified
L07 models and the immutable `evidence/ms04-l07/frozen-l08.json`. With the
tracking server already healthy, run these commands from the repository root.

```powershell
uv run --no-project python services/ms04-ml-lifecycle/evaluate.py --lock-only
uv run --no-project python services/ms04-ml-lifecycle/evaluate.py
uv run --no-project python services/ms04-ml-lifecycle/evaluate.py --verify-persistence
```

The first command verifies the model files against the freeze, the matching
MLflow artifacts and the Gold release registry before opening test manifests.
Evaluation mounts the official test in a network-isolated CPU worker and
derives the primary results from the official predictions. The evaluator
keeps previous complete predictions for metrics replay and uploads to a
separate `vq360-l08-scientific-evaluation` experiment.

See `evidence/ms04-l08/report.md` for the comparison and links to individual
runs. The local directory keeps the pre-test lock, predictions, replay
receipts and remote artifact verification. Treat L08 comparisons as
exploratory and confirm recommendations on an independent cohort before
industrial promotion.
