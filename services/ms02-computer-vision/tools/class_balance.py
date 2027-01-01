"""Repeat-factor sampling for a rare class on the TRAIN list only: tested here, embedded verbatim in the notebook.

Pure Python. Washer has a single source (286 images); a loss weight cannot add diversity, so the only cheap lever is how
often its images are drawn. LVIS repeat-factor sampling: with f_c the share of training images that hold class c and t a
threshold, a class has factor r_c = max(1, sqrt(t / f_c)) and an image the largest factor of its classes. The factor is
turned into a whole number of repeats deterministically (the fractional part by a hash of the file name), capped at
`max_repeat` so that a rare image is never memorised, and the result is a list of file paths that repeats some images.
Validation and test lists are never passed through this module, and a repeated line is the same file, so no group can
leak: it only changes how many times the same training image is drawn.
"""

from __future__ import annotations

import hashlib
import math


def class_shares(image_classes: dict[str, set[int]]) -> dict[int, float]:
    """Share of the images that contain each class."""
    total = len(image_classes) or 1
    counts: dict[int, int] = {}
    for classes in image_classes.values():
        for c in classes:
            counts[c] = counts.get(c, 0) + 1
    return {c: n / total for c, n in counts.items()}


def repeat_factors(image_classes: dict[str, set[int]], threshold: float, max_repeat: int = 3) -> dict[str, float]:
    """Image -> repeat factor in [1, max_repeat]; images without a box keep 1."""
    if not 0 < threshold <= 1:
        raise ValueError("threshold must be in (0, 1]")
    shares = class_shares(image_classes)
    per_class = {c: max(1.0, math.sqrt(threshold / f)) for c, f in shares.items()}
    return {
        image: min(float(max_repeat), max((per_class[c] for c in classes), default=1.0))
        for image, classes in image_classes.items()
    }


def repeats(image: str, factor: float, seed: int = 42) -> int:
    """A whole number of draws: the integer part, plus one more with probability equal to the fractional part."""
    whole = int(factor)
    draw = int(hashlib.sha256(f"{seed}:{image}".encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
    return whole + (1 if draw < factor - whole else 0)


def balanced_train_list(image_classes: dict[str, set[int]], threshold: float, max_repeat: int = 3, seed: int = 42):
    """(paths with repeats, per-class box-image counts before and after) for the training list."""
    factors = repeat_factors(image_classes, threshold, max_repeat)
    paths, after = [], {}
    for image in sorted(image_classes):
        n = repeats(image, factors[image], seed)
        paths += [image] * n
        for c in image_classes[image]:
            after[c] = after.get(c, 0) + n
    before: dict[int, int] = {}
    for classes in image_classes.values():
        for c in classes:
            before[c] = before.get(c, 0) + 1
    return paths, {"images_with_class_before": before, "images_with_class_after": after, "list_length": len(paths)}
