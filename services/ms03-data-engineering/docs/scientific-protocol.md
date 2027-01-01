# MS03 scientific split protocol · Gold 1.0

Use the catalogue and an integrity-checked Silver release as inputs. The Gold stage preserves
the official MVTec AD split in `original_split`. Only the normal images of the official train
participate in the seeded split. For Bottle, seed 42 and a 20% validation target give 167 train
images, 42 validation images and all 83 official test images. The primary test is a separate
subset of those 83 images.

Apply the same split calculation independently to Metal Nut and Screw.
Each archive maps to its own catalogue entry, relative source tree and image
identifier namespace. Preserve native RGB or grayscale and all decoded image
dimensions. Relational validation checks mask dimensions against the associated
image and verifies the reported anomaly area before Gold publication.

## Duplicate policy

Gold compares the SHA-256 of the encoded files and independently recomputes the SHA-256 of
decoded pixels for every image. It also compares all pairs using a 256-bit horizontal difference
hash from a 17×16 luminance thumbnail resized with Lanczos. Hamming distance up to 8 indicates
a candidate. Candidates advance to native pixel comparison if the mean absolute difference
between their 64×64 Lanczos luminance thumbnails is at most 1 on the 8-bit scale.

Confirmation requires the same shape and mode with 8-bit samples. At native resolution, the
mean absolute difference must be at most 1 and at least 99% of samples must differ by at most 3.
Record rejected candidates and their distances in the leakage report. The conservative pixel
gate distinguishes very close copies from objects that share an industrial shape or background.
This policy targets aligned near-copies. Crops, rotations, some re-encodings and other substantial
transformations may escape screening. Close candidates requiring geometry or encoding review
block qualification. These thresholds are fixed for Gold schema 1.0 before any ML evaluation.

Treat connected confirmed pairs as indivisible groups. Any confirmed group crossing the official
train/test boundary blocks Gold publication and is reported with both original splits intact.
Within the official train, order groups by the SHA-256 of the seed and group identifier, then use
group sizes to select an attainable nonempty validation set closest to the target. Keep the
remaining groups in train. The allocation is independent of input row order.

## Historical exposure and evaluation

Preserve the three historical exposure fields in all four manifests. Remove a test image from
the primary subset if it was previously seen, was used in demo training, has an ambiguous match,
or belongs to a confirmed duplicate group containing such an image. Keep all of these rows in
the official test and report each exclusion.

The available Bottle audit identifies 24 official train images used in the demonstration model.
It also records `test/good/000.png` and `test/broken_large/000.png` as previously seen. The latter
two were displayed in the demonstration and are absent from the 81-row primary subset even though
their demo-training status is `confirmed_not_used`. The primary subset indicates absence of
recorded exposure. Available evidence cannot establish a fully blind test.

Metal Nut and Screw have no configured historical training evidence. Their
rows remain `unknown` for demo-training status. A primary subset that contains
the whole official test still carries that uncertainty.

For future work, train a new model independently of the demonstration model. Fit only on the
scientific train. Choose hyperparameters without consulting the official test and calibrate
thresholds using normal validation images only. Reserve the official test and its primary subset
for final evaluation. Report both when comparing with the official benchmark.

The official reference manifests together retain 292 images and 63 mask references. Source
images, labels and masks remain at their original relative paths. Publication uses an atomic
directory rename on one filesystem. A retry verifies the previously published checksums and
preserves the initial timestamp.

## Qualified split counts

| Dataset | Train | Validation | Official test | Primary test | Exact pairs | Perceptual candidates | Confirmed cross-split pairs |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Bottle | 167 | 42 | 83 | 81 | 0 | 580 | 0 |
| Metal Nut | 176 | 44 | 115 | 115 | 0 | 0 | 0 |
| Screw | 256 | 64 | 160 | 160 | 0 | 1 | 0 |

The Screw candidate failed the 64×64 thumbnail threshold. All three release
reports record zero unresolved candidates.

The [Gold consumption contract](gold-consumption.md) describes version pinning,
integrity and sampling for MS02 and MS04.
