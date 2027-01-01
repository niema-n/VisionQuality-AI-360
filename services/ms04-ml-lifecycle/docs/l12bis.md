# L12 bis product lifecycle

L12 bis extends the catalogue with local admission, offline dataset intake,
experiments and governed serving. The nine historical registry versions and
their original blobs remain frozen. Screen both PNG bytes and decoded RGB
pixels against the L08 exclusion list before preparing a new dataset or
training. Retain the original access controls on the exclusion list and
inputs. Screw remains diagnostic and requires human review.

## Add a product

1. In an isolated environment, back up both SQLite databases before applying
   migrations. MS04 creates the catalogue at startup. For an offline
   rollback, stop the writer and run `python -m ms04_registry.products
   --database /governance/registry.db downgrade`. `upgrade` restores the
   archived product table. MS01 migrates the legacy product constraint on
   startup. Use `python -m ms01_inspection.migrate downgrade
   /inspections/workflow.db` with writers stopped. Downgrade stops if
   the database has inspected products the old schema cannot represent.
2. Register a new product via `python -m ms04_registry.products --database
   /governance/registry.db add ceramic_cap 'Ceramic Cap'`. Product codes are
   stable slugs. For a new MVTec AD category use `--origin mvtec_ad` and
   record the official category, source and applicable licence before
   staging. The native layout keeps the official `test` for evaluation and
   takes a deterministic 20% calibration holdout from `train/good`. The
   importer uses image-level labels. Mask validation and pixel metrics need
   a separate annotated-data qualification.
3. Stage read-only PNG inputs with `python
   services/ms03-data-engineering/tools/custom_release.py INPUT OUTPUT
   --product ceramic_cap --origin custom --license LICENSE-ID --exclusions
   L08-DIGESTS`. Custom directories are `train/normal`, `validation/normal`,
   `evaluation/normal`, and `evaluation/<defect>`. Pandera checks uniqueness
   of paths and bytes/pixels, types, dimensions, and label syntax. The
   importer rejects unexpected paths and links. Source and output are
   disjoint. Exact or decoded duplicates are rejected. A separate review
   of near duplicates and acquisition groups is needed for real data.
4. In the resulting content-addressed directory run `dvc init --no-scm`,
   `dvc add data --no-relink`, and `dvc status --json`. Keep the release,
   DVC cache and manifest in the approved off-Git storage. This qualification
   used local DVC storage. Retain the manifest and DVC pointer alongside
   the model receipt for recovery.
5. Run `services/ms04-ml-lifecycle/tools/train_product.py --help` in the CPU
   benchmark image. Supply the release, a fresh output directory, the
   pinned local ResNet-18 backbone, the exclusion list and a JSON training
   configuration (`size`, `seed`, `batch_size`, `coreset_sampling_ratio`). The tool
   fits PatchCore on normal train images, calibrates the thresholds on the
   validation normals, then evaluates the held-out labelled set. Its
   optional frozen-source comparison uses the source thresholds without
   target calibration. Retain `receipt.json` and its model artifact.
6. Use `python -m ms04_registry.enroll_product --mlflow http://mlflow:5000
   --database /governance/registry.db --output TRAINING_OUTPUT` on a trusted
   administration path. This verifies the uploaded artifact and the
   evaluation receipt and registers the exact version. Synthetic fixtures
   require qualification mode for approval and deployment in the
   experimental environment. Distinct human approver and deployer sessions
   are verified by MS07. Serve the selected version by registry digest.

## Interfaces and evidence

- `GET /ms04/v1/products` serves the catalogue. MS02 `POST /ms02/v1/recognitions`
  uses active experimental colour prototypes, with `unknown` for distance
  or ambiguity. The known/unknown smoke test measures fixture behaviour.
  Its results do not estimate performance under production lighting.
- The operator may submit a known product to MS01. Heatmaps are saved with
  the exact inspection, weight SHA-256, model registry version and PNG
  SHA-256. The existing inspection visibility policy applies to retrieval.
  Historical inspections have no reconstructed heatmap. Business severity
  and supervised defect types need independent annotated data.
- MS05 introspection and Prefect use separate credentials. Deployment order
  on the verification stack is MS07 authority, MS04, MS02, MS01/gateway,
  then MS05. Primary MS07 rollout requires its own maintenance, backup and
  confirmed rotation. See the [MS05 README](../../ms05-quality-intelligence/README.md).
- Local qualification evidence is under `evidence/ms04-l12bis/`.

## Qualified cohorts

`ceramic_cap` is a synthetic qualification fixture with 16 training, 8
calibration and 24 evaluation images. DVC checkout restored all 48 SHA-256
fingerprints. The new PatchCore candidate registered as version 1 and served
only in the experimental QA stack. The frozen Bottle PatchCore transfer
experiment reached AUROC 1.0 with a false-positive rate of 100% at the
original threshold, which rules it out as a working inspection threshold.

The Toothbrush archive came from the MVTec download host. The imported
cohort retains 48 training, 12 calibration and 42 official test images.
Its DVC checkout restored all 102 SHA-256 fingerprints.
The archive is CC BY-NC-SA 4.0 and intended for non-commercial research.
The local release records the source URL, size and observed SHA-256
separately. Toothbrush is admitted to the catalogue without a model.
Its binary defect labels cannot support supervised defect subtypes or a
business severity scale. See the [MVTec AD licence terms](https://www.mvtec.com/research-teaching/datasets/mvtec-ad).
