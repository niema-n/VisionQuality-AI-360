# MS03 Gold consumption for MS02 and MS04

Pin a release by `(dataset_id, gold_version)`. The catalogue recognizes
`mvtec_ad-bottle`, `mvtec_ad-metal_nut`, and `mvtec_ad-screw`, plus the synthetic CC0 qualification dataset `synthetic-disc` (no scientific value). Gold schema 1.0
uses full lowercase SHA-256 versions. The Gold provenance links the parent
`silver_version` and the SHA-256 of its checksum index. The Gold manifest column
`dataset_version` contains that parent version. The `gold_version` column is
the version used to select this release.

## Locate and verify the release

1. Use the MS03 catalogue and versions endpoints with a JWT for `vq360-ms03`
   bearing `datasets:read`. The publications endpoint for the pinned version
   must list a ready Gold layer with quality decision `PASS`.
2. Obtain the qualified bundle and source snapshot through the local DVC
   registry or an operator-approved export of the ready publication. The
   catalogue API reports status and quality. Storage credentials and internal
   object keys are private to the storage deployment.
3. Verify the bundle against `checksums.json`, the pinned version and the
   parent checksum from `provenance.json`. The parent Bronze manifest
   `bronze/files.parquet` maps each image and mask path to its SHA-256 and
   length. Verify those properties on the downloaded bytes before use.

Storage references are scoped by `(dataset_id, version, layer, relative_path)`.
Image and mask files are stored as Bronze references `source/<relative_path>`.
Gold references name the manifests and reports in the Gold bundle. In the
private S3 bucket, the content address is `sha256/<first-two-hex>/<sha256>`.
The same digest may share one object across products. Resolve references in
the pinned dataset. An object address or filename such as
`test/good/000.png` alone does not identify a dataset row. Paths are relative
POSIX paths within the original category root. Identifiers and both source
hashes are present in each manifest row when applicable.

## Split and sampling rules

| Manifest | Use |
| --- | --- |
| `train.parquet` | Fit on these normal images from the official train. |
| `validation.parquet` | Tune and calibrate on these disjoint normal images. |
| `test-official.parquet` | Evaluate against the complete official test. |
| `test-primary.parquet` | Report a separate score on the subset with no recorded or possible exposure under the protocol. |

The official and primary test manifests intentionally overlap. Use `image_id`
to reference samples and `duplicate_group` to keep related images together
when sampling. Publish a separate evaluation protocol if you merge products
or rebalance evaluation subsets. Pixel mode, channel count and dimensions
describe the native files. Transform the mask with the same geometry as its
image for any model input and preserve binary mask semantics.

Use `distribution.json` to check counts and `leakage.json` to inspect confirmed
groups, test exclusions and unresolved pairs. `demo_training_status=unknown`
means no training evidence was available. Preserve this value and the
`previously_seen_demo` and `used_in_demo_training` fields when deriving evaluation
data. The primary subset provides no proof of historical blindness. Preserve the
original attribution and comply with the CC BY-NC-SA 4.0 dataset terms.
See the [scientific protocol](scientific-protocol.md).
