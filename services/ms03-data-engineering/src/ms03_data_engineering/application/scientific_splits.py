"""Keep official splits intact while isolating duplicate groups and historical exposure."""

from collections import defaultdict
from dataclasses import dataclass
from itertools import combinations
from pathlib import Path

import numpy as np
import pandas as pd
from PIL import Image

from ms03_data_engineering.application.pipeline import canonical_json, content_digest
from ms03_data_engineering.dataset_audit import DEMO_AMBIGUOUS, DEMO_USED, pixel_sha256
from ms03_data_engineering.infrastructure.paths import resolve_confined

DETECTION = {
    "method": "dhash256-lanczos-plus-spatial-confirmation-v1",
    "hamming_max": 8,
    "thumbnail_mean_absolute_max": 1,
    "decoded_mean_absolute_max": 1,
    "sample_difference_tolerance": 3,
    "sample_within_tolerance_percent_min": 99,
}


class ScientificConflict(ValueError):
    """A scientifically qualified split cannot be published."""

    def __init__(self, message: str, report: dict):
        super().__init__(message)
        self.report = report


@dataclass(frozen=True)
class SplitConfig:
    seed: int = 42
    validation_percent: int = 20

    def __post_init__(self):
        if not 1 <= self.validation_percent <= 99:
            raise ValueError("validation-percent must be in [1, 99]")


@dataclass(frozen=True)
class Fingerprint:
    path: Path
    difference_hash: int
    thumbnail: np.ndarray


def _fingerprint(path: Path, expected: str) -> Fingerprint:
    with Image.open(path) as image:
        if pixel_sha256(np.asarray(image), image.mode) != expected:
            raise ValueError("decoded pixel hash differs from Silver")
        gray = image.convert("L")
        small = np.asarray(gray.resize((17, 16), Image.Resampling.LANCZOS))
        packed = np.packbits(small[:, 1:] > small[:, :-1])
        thumb = np.asarray(gray.resize((64, 64), Image.Resampling.LANCZOS), dtype=np.int16)
    return Fingerprint(path, int.from_bytes(packed.tobytes()), thumb)


def _confirm(a: Path, b: Path) -> str:
    with Image.open(a) as left, Image.open(b) as right:
        if left.mode != right.mode or left.size != right.size:
            return "unresolved_geometry"
        x, y = np.asarray(left), np.asarray(right)
    if x.dtype != np.uint8 or y.dtype != np.uint8:
        return "unresolved_encoding"
    difference = np.abs(np.subtract(x, y, dtype=np.int16))
    close = np.count_nonzero(difference <= DETECTION["sample_difference_tolerance"])
    if (int(difference.sum()) <= DETECTION["decoded_mean_absolute_max"] * difference.size
            and close * 100 >= DETECTION["sample_within_tolerance_percent_min"] * difference.size):
        return "confirmed"
    return "decoded_threshold_not_met"


def scan_duplicates(images: pd.DataFrame, source: Path) -> dict:
    """Check all pairs against exact hashes and the fixed perceptual protocol."""
    records = list(images.sort_values("image_id").itertuples(index=False))
    fingerprints = {
        row.image_id: _fingerprint(resolve_confined(source, row.relative_image_path), row.pixel_sha256) for row in records
    }
    exact, candidates = [], []
    for left, right in combinations(records, 2):
        byte_match = left.image_sha256 == right.image_sha256
        pixel_match = left.pixel_sha256 == right.pixel_sha256
        pair = {"left": left.image_id, "right": right.image_id,
                "left_official": left.original_split, "right_official": right.original_split}
        if byte_match or pixel_match:
            exact.append({**pair, "byte_match": byte_match, "pixel_match": pixel_match})
            continue
        a, b = fingerprints[left.image_id], fingerprints[right.image_id]
        distance = (a.difference_hash ^ b.difference_hash).bit_count()
        if distance > DETECTION["hamming_max"]:
            continue
        thumbnail_delta = int(np.abs(a.thumbnail - b.thumbnail).sum())
        verdict = "thumbnail_threshold_not_met"
        if thumbnail_delta <= DETECTION["thumbnail_mean_absolute_max"] * a.thumbnail.size:
            verdict = _confirm(a.path, b.path)
        candidates.append({**pair, "hamming": distance, "thumbnail_absolute_sum": thumbnail_delta, "verdict": verdict})
    return {"detection": DETECTION, "pairs_compared": len(records) * (len(records) - 1) // 2,
            "exact": exact, "perceptual_candidates": candidates}


def _validation_groups(groups: dict[str, list[str]], config: SplitConfig) -> set[str]:
    """Select the attainable nonempty validation count closest to the target."""
    ordered = sorted(groups, key=lambda group: (content_digest(canonical_json([config.seed, group])), group))
    total = sum(len(members) for members in groups.values())
    target = (total * config.validation_percent + 50) // 100
    reachable = {0: None}
    for group in ordered:
        size = len(groups[group])
        for previous in tuple(reachable):
            reachable.setdefault(previous + size, (previous, group))
    feasible = [count for count in reachable if 0 < count < total]
    if not feasible:
        raise ScientificConflict("duplicate groups cannot yield both train and validation", {"groups": groups})
    count = min(feasible, key=lambda n: (abs(n - target), n))
    chosen = set()
    while count:
        count, group = reachable[count]
        chosen.add(group)
    return chosen


def assign_splits(images: pd.DataFrame, report: dict, config: SplitConfig) -> tuple[pd.DataFrame, dict]:
    """Assign only normal official train rows, keeping confirmed groups intact."""
    images = images.sort_values("image_id").copy()
    memberships = {row.image_id: row.original_split for row in images.itertuples(index=False)}
    if set(memberships.values()) != {"train", "test"} or images.loc[images.original_split.eq("train"), "label"].ne("normal").any():
        raise ScientificConflict("expected normal train and an official test split", report)
    confirmed = [*report["exact"], *(p for p in report["perceptual_candidates"] if p["verdict"] == "confirmed")]
    conflicts = [pair for pair in confirmed if memberships[pair["left"]] != memberships[pair["right"]]]
    unresolved = [pair for pair in report["perceptual_candidates"] if pair["verdict"].startswith("unresolved_")]
    report = {**report, "official_conflicts": conflicts, "unresolved": unresolved}
    if conflicts or unresolved:
        raise ScientificConflict("confirmed cross-split duplicates or unresolved near-duplicates", report)

    roots = dict.fromkeys(memberships)

    def root(image_id):
        while roots[image_id] is not None:
            image_id = roots[image_id]
        return image_id

    for pair in confirmed:
        a, b = sorted((root(pair["left"]), root(pair["right"])))
        if a != b:
            roots[b] = a

    images["duplicate_group"] = images["image_id"].map(root)
    train_groups = defaultdict(list)
    for record in images.loc[images.original_split.eq("train")].itertuples(index=False):
        train_groups[record.duplicate_group].append(record.image_id)
    validation = _validation_groups(train_groups, config)
    images["scientific_split"] = images["original_split"]
    images.loc[images.duplicate_group.isin(validation), "scientific_split"] = "validation"

    # An exposed member taints its whole confirmed group. Ambiguity counts as possible exposure.
    exposed = (
        images.previously_seen_demo | images.used_in_demo_training | images.demo_training_status.isin([DEMO_USED, DEMO_AMBIGUOUS])
    )
    exposed_groups = set(images.loc[exposed, "duplicate_group"])
    test = images.original_split.eq("test")
    images["primary_exclusion"] = ""
    images.loc[test & images.duplicate_group.isin(exposed_groups), "primary_exclusion"] = "confirmed_group_exposure"
    images.loc[test & exposed, "primary_exclusion"] = "known_or_possible_exposure"
    report["confirmed_groups"] = {
        key: group.image_id.tolist() for key, group in images.groupby("duplicate_group", sort=True) if len(group) > 1
    }
    return images, report
