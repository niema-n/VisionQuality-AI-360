"""MS03 Data Engineering Service - read-only inventory and quality audit of an image anomaly dataset.

Expected layout (MVTec AD style)::

    <root>/train/good/*.png
    <root>/test/<good|defect_type>/*.png
    <root>/ground_truth/<defect_type>/<stem><mask_suffix>.png

The dataset is never modified: files are only opened for reading, and the output directory must be
outside the dataset root. Every output except ``audit_run_metadata.json`` is deterministic, so two
runs over the same bytes produce byte-identical manifests and reports.

Usage::

    python -m ms03_data_engineering.dataset_audit --dataset-root DIR --config FILE --output-dir DIR \
        [--demo-training-dir DIR]

Exit code: 0 = quality gate PASS, 1 = FAIL, 2 = usage error.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import platform
import re
import statistics
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

import numpy as np
from PIL import Image, UnidentifiedImageError

TOOL_NAME = "ms03-dataset-audit"
TOOL_VERSION = "0.2.0"
# 1.1 (T2.2): additive change - new manifest column `demo_training_status`, new checks and summary fields.
SCHEMA_VERSION = "1.1"
DEMO_USED, DEMO_NOT_USED, DEMO_UNKNOWN, DEMO_AMBIGUOUS = "confirmed_used", "confirmed_not_used", "unknown", "ambiguous"
NORMAL_TYPE = "good"
SPLITS = ("train", "test")
MASK_DIR = "ground_truth"
EXT_TO_FORMAT = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".bmp": "BMP", ".tif": "TIFF", ".tiff": "TIFF"}
MODE_CHANNELS = {"1": 1, "L": 1, "P": 1, "I": 1, "F": 1, "I;16": 1, "LA": 2, "RGB": 3, "YCbCr": 3, "RGBA": 4, "CMYK": 4}
ERROR, WARNING = "error", "warning"
CHUNK = 1 << 20

MANIFEST_COLUMNS = [
    "image_id",
    "dataset_name",
    "product_category",
    "original_split",
    "relative_image_path",
    "label",
    "defect_type",
    "relative_mask_path",
    "image_sha256",
    "mask_sha256",
    "width",
    "height",
    "channels",
    "file_size_bytes",
    "image_valid",
    "mask_valid",
    "defect_area_ratio",
    "previously_seen_demo",
    # Extra columns (beyond the required minimum).
    "image_format",
    "pixel_mode",
    "pixel_dtype",
    "pixel_sha256",
    "used_in_demo_training",
    "issues",
    "demo_training_status",  # schema 1.1
]


# --------------------------------------------------------------------------------------------- helpers
def sha256_file(path: Path) -> str:
    """SHA-256 of the raw file bytes (streamed, read-only)."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def pixel_sha256(array: np.ndarray, mode: str) -> str:
    """SHA-256 of the decoded pixels (detects duplicates that differ only by encoding)."""
    digest = hashlib.sha256(f"{mode}|{array.dtype.str}|{array.shape}".encode())
    digest.update(np.ascontiguousarray(array).tobytes())
    return digest.hexdigest()


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9_]+", "_", text.lower()).strip("_")


def make_image_id(dataset_name: str, category: str, split: str, defect_type: str, stem: str) -> str:
    """Deterministic identifier derived only from the logical position of the image."""
    return "-".join(slug(part) for part in (dataset_name, category, split, defect_type, stem))


@dataclass
class ImageInfo:
    decoded: bool = False
    error: str = ""
    image_format: str = ""
    mode: str = ""
    width: int = 0
    height: int = 0
    channels: int = 0
    dtype: str = ""
    pixel_sha256: str = ""
    array: np.ndarray | None = field(default=None, repr=False)


def inspect_image(path: Path, keep_array: bool = False) -> ImageInfo:
    """Really decode the image: header check (verify) then a full pixel load."""
    info = ImageInfo()
    if path.stat().st_size == 0:
        info.error = "empty_file"
        return info
    try:
        with Image.open(path) as img:
            img.verify()
        with Image.open(path) as img:
            img.load()
            info.image_format = img.format or ""
            info.mode = img.mode
            info.width, info.height = img.size
            array = np.asarray(img)
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as exc:
        info.error = f"undecodable: {type(exc).__name__}"
        return info
    info.decoded = True
    info.channels = MODE_CHANNELS.get(info.mode, array.shape[2] if array.ndim == 3 else 1)
    info.dtype = str(array.dtype)
    info.pixel_sha256 = pixel_sha256(array, info.mode)
    if keep_array:
        info.array = array
    return info


# --------------------------------------------------------------------------------------------- audit
@dataclass
class AuditConfig:
    dataset_name: str
    product_category: str
    mask_suffix: str = "_mask"
    expected_counts: dict[str, int] = field(default_factory=dict)
    previously_seen_demo: list[str] = field(default_factory=list)
    license_files: list[str] = field(default_factory=lambda: ["license.txt"])
    # T2.2 hardening (defaults keep the T2.1 behaviour, except the licence which is now mandatory).
    license_required: bool = True
    allowed_splits: list[str] = field(default_factory=lambda: list(SPLITS))
    allowed_defect_types: list[str] | None = None  # None = any defect type accepted
    allowed_train_defect_types: list[str] | None = None  # None = anomalous train images are only a warning

    def __post_init__(self) -> None:
        if not self.dataset_name or not self.product_category:
            raise ValueError("dataset_name and product_category are required")
        if any(not isinstance(v, int) or v < 0 for v in self.expected_counts.values()):
            raise ValueError("expected_counts values must be non-negative integers")
        if not set(self.allowed_splits) <= set(SPLITS) or not self.allowed_splits:
            raise ValueError(f"allowed_splits must be a non-empty subset of {SPLITS}")
        for rel in [*self.previously_seen_demo, *self.license_files]:
            p = PurePosixPath(rel)
            if p.is_absolute() or ".." in p.parts or "\\" in rel:
                raise ValueError(f"paths in the configuration must be relative and confined: {rel!r}")

    @classmethod
    def from_file(cls, path: Path) -> AuditConfig:
        data = json.loads(path.read_text(encoding="utf-8"))
        data = {k: v for k, v in data.items() if not k.startswith("_")}
        unknown = sorted(set(data) - set(cls.__dataclass_fields__))
        if unknown:
            raise ValueError(f"unknown configuration keys: {unknown}")
        return cls(**data)


@dataclass
class AuditResult:
    records: list[dict[str, Any]]
    sha_rows: list[dict[str, Any]]
    profile: dict[str, Any]
    quality: dict[str, Any]

    @property
    def passed(self) -> bool:
        return self.quality["decision"] == "PASS"


def _numeric_stats(values: list[int]) -> dict[str, Any]:
    if not values:
        return {"count": 0, "min": None, "max": None, "mean": None, "total": 0}
    return {
        "count": len(values),
        "min": min(values),
        "max": max(values),
        "mean": round(statistics.fmean(values), 2),
        "total": sum(values),
    }


def confined_files(root: Path) -> tuple[list[Path], list[tuple[str, str]]]:
    """Regular files under ``root`` (sorted), plus rejected entries (relative path, reason).

    Symbolic links are never followed or read, and any entry whose resolved path leaves the root is rejected.
    """
    root = root.resolve()
    accepted: list[Path] = []
    rejected: list[tuple[str, str]] = []
    for path in sorted(root.rglob("*"), key=lambda p: p.relative_to(root).as_posix()):
        rel = path.relative_to(root).as_posix()
        if path.is_symlink():
            rejected.append((rel, "symlink_not_allowed"))
            continue
        if not path.resolve().is_relative_to(root):
            rejected.append((rel, "path_outside_root"))
            continue
        if path.is_file():
            accepted.append(path)
    return accepted, rejected


def _hash_demo_dir(demo_dir: Path) -> tuple[list[dict[str, str]], list[tuple[str, str]]]:
    files, rejected = confined_files(demo_dir)
    rows = []
    for path in files:
        info = inspect_image(path)
        rows.append({"name": path.relative_to(demo_dir.resolve()).as_posix(), "file_sha256": sha256_file(path),
                     "pixel_sha256": info.pixel_sha256})
    return rows, rejected


def audit_dataset(root: Path, config: AuditConfig, demo_training_dir: Path | None = None) -> AuditResult:
    root = root.resolve()
    if not root.is_dir():
        raise ValueError(f"dataset root is not a directory: {root.name}")
    if demo_training_dir is not None and not demo_training_dir.is_dir():
        raise ValueError("demo training directory does not exist")
    issues: list[dict[str, str]] = []

    def add_issue(rel: str, severity: str, code: str, detail: str = "") -> None:
        issues.append({"relative_path": rel, "severity": severity, "code": code, "detail": detail})

    files, rejected = confined_files(root)
    for rel, reason in rejected:
        add_issue(rel, ERROR, reason, "entry not read")
    sha_rows: list[dict[str, Any]] = []
    images: list[tuple[str, str, Path]] = []  # (split, defect_type, path)
    masks: dict[str, Path] = {}  # relative path -> path
    other_files: list[str] = []
    license_lower = {name.lower() for name in config.license_files}

    for path in files:
        rel = PurePosixPath(path.relative_to(root).as_posix())
        parts = rel.parts
        ext = rel.suffix.lower()
        if len(parts) == 3 and parts[0] in config.allowed_splits and ext in EXT_TO_FORMAT:
            kind = "image"
            images.append((parts[0], parts[1], path))
        elif len(parts) == 3 and parts[0] == MASK_DIR and ext in EXT_TO_FORMAT:
            kind = "mask"
            masks[str(rel)] = path
        elif len(parts) == 3 and ext in EXT_TO_FORMAT:
            kind = "other"
            other_files.append(str(rel))
            add_issue(str(rel), ERROR, "unexpected_split", f"split {parts[0]!r} not in {config.allowed_splits}")
        elif len(parts) == 1 and rel.name.lower() in license_lower:
            kind = "license"
        elif len(parts) == 1 and rel.name.lower().startswith("readme"):
            kind = "readme"
        else:
            kind = "other"
            other_files.append(str(rel))
            add_issue(str(rel), WARNING, "unexpected_file", "file outside the expected layout")
        sha_rows.append(
            {"relative_path": str(rel), "file_kind": kind, "sha256": sha256_file(path), "file_size_bytes": path.stat().st_size}
        )
    sha_by_rel = {row["relative_path"]: row for row in sha_rows}

    # Masks are decoded once; keep arrays only for the mask checks.
    mask_infos: dict[str, ImageInfo] = {rel: inspect_image(p, keep_array=True) for rel, p in masks.items()}
    used_masks: set[str] = set()
    seen_demo = {PurePosixPath(p).as_posix() for p in config.previously_seen_demo}

    records: list[dict[str, Any]] = []
    for split, defect_type, path in images:
        rel = path.relative_to(root).as_posix()
        stem, ext = path.stem, path.suffix.lower()
        info = inspect_image(path)
        row_issues: list[str] = []

        def flag(severity: str, code: str, detail: str = "", _rel: str = rel, _row: list[str] = row_issues) -> None:
            _row.append(code)
            add_issue(_rel, severity, code, detail)

        if not info.decoded:
            flag(ERROR, info.error.split(":")[0], info.error)
        else:
            if info.width <= 0 or info.height <= 0:
                flag(ERROR, "invalid_dimensions", f"{info.width}x{info.height}")
            if info.image_format != EXT_TO_FORMAT[ext]:
                flag(ERROR, "format_extension_mismatch", f"{ext} file decoded as {info.image_format}")
        label = "normal" if defect_type == NORMAL_TYPE else "anomalous"
        if config.allowed_defect_types is not None and defect_type not in config.allowed_defect_types:
            flag(ERROR, "unexpected_defect_type", defect_type)
        if split == "train" and config.allowed_train_defect_types is not None:
            if defect_type not in config.allowed_train_defect_types:
                flag(ERROR, "unexpected_train_label", defect_type)
        elif split == "train" and label == "anomalous":
            flag(WARNING, "anomalous_in_train", defect_type)

        mask_rel, mask_sha, mask_valid, ratio = "", "", None, 0.0
        if label == "anomalous":
            candidate = f"{MASK_DIR}/{defect_type}/{stem}{config.mask_suffix}.png"
            if candidate not in masks:
                mask_valid, ratio = False, None
                flag(ERROR, "missing_mask", candidate)
            else:
                used_masks.add(candidate)
                mask_rel, mask_sha = candidate, sha_by_rel[candidate]["sha256"]
                mask_valid, ratio, mask_codes = check_mask(mask_infos[candidate], info)
                for code in mask_codes:
                    flag(ERROR, code, candidate)

        image_valid = info.decoded and not any(
            code in row_issues for code in ("empty_file", "undecodable", "invalid_dimensions", "format_extension_mismatch")
        )
        records.append(
            {
                "image_id": make_image_id(config.dataset_name, config.product_category, split, defect_type, stem),
                "dataset_name": config.dataset_name,
                "product_category": config.product_category,
                "original_split": split,
                "relative_image_path": rel,
                "label": label,
                "defect_type": defect_type,
                "relative_mask_path": mask_rel,
                "image_sha256": sha_by_rel[rel]["sha256"],
                "mask_sha256": mask_sha,
                "width": info.width,
                "height": info.height,
                "channels": info.channels,
                "file_size_bytes": sha_by_rel[rel]["file_size_bytes"],
                "image_valid": bool(image_valid),
                "mask_valid": mask_valid,
                "defect_area_ratio": None if ratio is None else round(float(ratio), 8),
                "previously_seen_demo": rel in seen_demo,
                "image_format": info.image_format,
                "pixel_mode": info.mode,
                "pixel_dtype": info.dtype,
                "pixel_sha256": info.pixel_sha256,
                "used_in_demo_training": False,
                "issues": ";".join(row_issues),
                "demo_training_status": DEMO_UNKNOWN,
            }
        )

    orphan_masks = sorted(set(masks) - used_masks)
    for rel in orphan_masks:
        add_issue(rel, ERROR, "orphan_mask", "no image matches this mask")
    for rel in sorted(seen_demo - {r["relative_image_path"] for r in records}):
        add_issue(rel, WARNING, "demo_image_not_found", "listed in previously_seen_demo")
    if not records:
        add_issue(".", ERROR, "empty_dataset", "no image found under the allowed splits")
    present = {row["relative_path"].lower() for row in sha_rows if row["file_kind"] == "license"}
    missing_licenses = sorted(n for n in config.license_files if n.lower() not in present)
    if config.license_required:
        if not config.license_files:
            add_issue(".", ERROR, "missing_license", "license_required but no license_files configured")
        for name in missing_licenses:
            add_issue(name, ERROR, "missing_license", "mandatory licence file absent")

    # Uniqueness of identifiers.
    id_counts = Counter(r["image_id"] for r in records)
    duplicated_ids = sorted(i for i, n in id_counts.items() if n > 1)
    for image_id in duplicated_ids:
        add_issue(image_id, ERROR, "duplicate_image_id")

    # Dimension / mode consistency (warnings: a different size is legal but must be visible).
    valid = [r for r in records if r["image_valid"]]
    size_counts = Counter((r["width"], r["height"]) for r in valid)
    mode_counts = Counter(r["pixel_mode"] for r in valid)
    dominant_size = size_counts.most_common(1)[0][0] if size_counts else None
    dominant_mode = mode_counts.most_common(1)[0][0] if mode_counts else None
    for r in valid:
        if (r["width"], r["height"]) != dominant_size:
            add_issue(r["relative_image_path"], WARNING, "dimension_outlier", f"{r['width']}x{r['height']}")
        if r["pixel_mode"] != dominant_mode:
            add_issue(r["relative_image_path"], WARNING, "mode_outlier", r["pixel_mode"])

    exact_groups = _duplicate_groups(records, "image_sha256")
    pixel_groups = _duplicate_groups([r for r in records if r["pixel_sha256"]], "pixel_sha256")
    def spans_splits(group: dict[str, Any]) -> bool:
        return len({p.split("/")[0] for p in group["relative_image_paths"]}) > 1

    cross_split = [g for g in exact_groups if spans_splits(g)]
    cross_split_pixel = [g for g in pixel_groups if spans_splits(g)]
    for group in exact_groups:
        sev = ERROR if group in cross_split else WARNING
        code = "duplicate_train_test" if group in cross_split else "exact_duplicate"
        for rel in group["relative_image_paths"]:
            add_issue(rel, sev, code, group["sha256"][:16])
    # Same pixels across train/test is leakage even when the files differ (re-encoding, metadata).
    for group in cross_split_pixel:
        for rel in group["relative_image_paths"]:
            add_issue(rel, ERROR, "duplicate_train_test_pixel", group["sha256"][:16])

    demo_training = _match_demo_training(records, demo_training_dir, add_issue) if demo_training_dir else None

    issues.sort(key=lambda i: (i["relative_path"], i["code"], i["detail"]))
    records.sort(key=lambda r: r["image_id"])
    profile = _build_profile(root, config, records, sha_rows, mask_infos, size_counts, mode_counts)
    quality = _build_quality(
        config, records, masks, mask_infos, orphan_masks, duplicated_ids, exact_groups, pixel_groups, cross_split,
        issues, seen_demo, demo_training,
    )
    _add_hardening_checks(quality, config, records, issues, cross_split_pixel, missing_licenses, rejected)
    return AuditResult(records=records, sha_rows=sha_rows, profile=profile, quality=quality)


def check_mask(mask: ImageInfo, image: ImageInfo) -> tuple[bool, float | None, list[str]]:
    """Check mask shape, encoding and nonzero pixel fraction."""
    if not mask.decoded or mask.array is None:
        return False, None, ["mask_undecodable"]
    codes: list[str] = []
    arr = mask.array
    if arr.ndim != 2:
        codes.append("mask_not_single_channel")
        arr = arr[..., 0]
    if image.decoded and (mask.width, mask.height) != (image.width, image.height):
        codes.append("mask_size_mismatch")
    values = set(np.unique(arr).tolist())
    if arr.dtype == bool:
        values = {255 if v else 0 for v in values}
    if not values <= {0, 255}:
        codes.append("mask_non_binary_values")
    ratio = float(np.count_nonzero(arr)) / float(arr.size) if arr.size else 0.0
    if ratio == 0.0:
        codes.append("mask_empty")
    return not codes, ratio, codes


def _duplicate_groups(records: list[dict[str, Any]], key: str) -> list[dict[str, Any]]:
    groups: dict[str, list[str]] = defaultdict(list)
    for r in records:
        groups[r[key]].append(r["relative_image_path"])
    return [
        {"sha256": digest, "relative_image_paths": sorted(paths)}
        for digest, paths in sorted(groups.items())
        if len(paths) > 1
    ]


def _match_demo_training(records: list[dict[str, Any]], demo_dir: Path, add_issue) -> dict[str, Any]:
    """Match demo-training images to dataset records.

    A demo file is matched only when exactly one record shares its file SHA-256 (or, failing that, its pixel
    SHA-256). Several candidates = ambiguous: nothing is marked as used. A record is ``confirmed_not_used`` only
    when every demo file was matched unambiguously; otherwise unmatched records stay ``unknown``.
    """
    by_file: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_pixel: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in records:
        by_file[r["image_sha256"]].append(r)
        if r["pixel_sha256"]:
            by_pixel[r["pixel_sha256"]].append(r)
    demo_rows, rejected = _hash_demo_dir(demo_dir)
    for rel, reason in rejected:
        add_issue(f"<demo>/{rel}", WARNING, f"demo_{reason}", "entry not read")
    matches, unmatched, ambiguous = [], [], []
    for row in demo_rows:
        candidates, method = by_file.get(row["file_sha256"], []), "file_sha256"
        if not candidates and row["pixel_sha256"]:
            candidates, method = by_pixel.get(row["pixel_sha256"], []), "pixel_sha256"
        if not candidates:
            unmatched.append(row["name"])
            add_issue(f"<demo>/{row['name']}", WARNING, "demo_file_unmatched")
        elif len(candidates) > 1:
            ids = sorted(c["image_id"] for c in candidates)
            ambiguous.append({"demo_file": row["name"], "matched_by": method, "candidate_image_ids": ids})
            add_issue(f"<demo>/{row['name']}", WARNING, "demo_match_ambiguous", ",".join(ids))
            for c in candidates:
                if c["demo_training_status"] != DEMO_USED:
                    c["demo_training_status"] = DEMO_AMBIGUOUS
        else:
            record = candidates[0]
            record["used_in_demo_training"] = True
            record["demo_training_status"] = DEMO_USED
            matches.append({"demo_file": row["name"], "image_id": record["image_id"], "matched_by": method,
                            "relative_image_path": record["relative_image_path"]})
    complete = not unmatched and not ambiguous and not rejected
    for r in records:
        if r["demo_training_status"] == DEMO_UNKNOWN and complete:
            r["demo_training_status"] = DEMO_NOT_USED
    matches.sort(key=lambda m: m["image_id"])
    return {
        "n_demo_files": len(demo_rows),
        "n_matched": len(matches),
        "n_ambiguous": len(ambiguous),
        "complete": complete,
        "matched_by": dict(Counter(m["matched_by"] for m in matches)),
        "by_split_and_type": dict(sorted(Counter(m["relative_image_path"].rsplit("/", 1)[0] for m in matches).items())),
        "unmatched_files": sorted(unmatched),
        "ambiguous": sorted(ambiguous, key=lambda a: a["demo_file"]),
        "matches": matches,
    }


def _add_hardening_checks(quality, config, records, issues, cross_split_pixel, missing_licenses, rejected) -> None:
    def check(name: str, ok: bool, details: Any) -> dict[str, Any]:
        return {"name": name, "status": "pass" if ok else "fail", "details": details}

    layout_codes = {"unexpected_split", "unexpected_defect_type", "unexpected_train_label"}
    layout = sorted({(i["relative_path"], i["code"]) for i in issues if i["code"] in layout_codes})
    quality["checks"] += [
        check("dataset_not_empty", bool(records), {"n_images": len(records)}),
        check("license_present", not config.license_required or (config.license_files and not missing_licenses),
              {"required": config.license_required, "missing": missing_licenses}),
        check("no_train_test_pixel_duplicates", not cross_split_pixel, {"groups": cross_split_pixel}),
        check("allowed_layout_and_labels", not layout, {"violations": [f"{p}: {c}" for p, c in layout]}),
        check("no_symlinks_or_escapes", not rejected, {"rejected": [f"{p}: {c}" for p, c in rejected]}),
    ]
    quality["summary"]["n_train_test_pixel_duplicate_groups"] = len(cross_split_pixel)
    quality["summary"]["n_rejected_entries"] = len(rejected)
    quality["summary"]["demo_training_status"] = dict(sorted(Counter(r["demo_training_status"] for r in records).items()))
    quality["duplicates"]["train_test_pixel"] = cross_split_pixel
    failed = any(c["status"] == "fail" for c in quality["checks"]) or quality["summary"]["n_issues_error"] > 0
    quality["decision"] = "FAIL" if failed else "PASS"


def _build_profile(root, config, records, sha_rows, mask_infos, size_counts, mode_counts) -> dict[str, Any]:
    counts: dict[str, int] = Counter(r["relative_image_path"].rsplit("/", 1)[0] for r in records)
    counts[MASK_DIR] = len(mask_infos)
    image_sizes = [r["file_size_bytes"] for r in records]
    mask_sizes = [row["file_size_bytes"] for row in sha_rows if row["file_kind"] == "mask"]
    return {
        "schema_version": SCHEMA_VERSION,
        "dataset_name": config.dataset_name,
        "product_category": config.product_category,
        "dataset_root_name": root.name,
        "tree": dict(sorted(counts.items())),
        "n_files_total": len(sha_rows),
        "n_images": len(records),
        "n_masks": len(mask_infos),
        "files_by_kind": dict(sorted(Counter(r["file_kind"] for r in sha_rows).items())),
        "extensions": dict(sorted(Counter(PurePosixPath(r["relative_path"]).suffix.lower() or "<none>" for r in sha_rows).items())),
        "total_size_bytes": sum(r["file_size_bytes"] for r in sha_rows),
        "image_file_size_bytes": _numeric_stats(image_sizes),
        "mask_file_size_bytes": _numeric_stats(mask_sizes),
        "image_dimensions": {f"{w}x{h}": n for (w, h), n in sorted(size_counts.items())},
        "image_width": _numeric_stats([r["width"] for r in records if r["image_valid"]]),
        "image_height": _numeric_stats([r["height"] for r in records if r["image_valid"]]),
        "image_channels": dict(sorted(Counter(str(r["channels"]) for r in records).items())),
        "image_pixel_modes": dict(sorted(mode_counts.items())),
        "image_pixel_dtypes": dict(sorted(Counter(r["pixel_dtype"] for r in records if r["pixel_dtype"]).items())),
        "image_formats": dict(sorted(Counter(r["image_format"] for r in records if r["image_format"]).items())),
        "mask_dimensions": dict(sorted(Counter(f"{i.width}x{i.height}" for i in mask_infos.values() if i.decoded).items())),
        "mask_pixel_modes": dict(sorted(Counter(i.mode for i in mask_infos.values() if i.decoded).items())),
        "mask_pixel_dtypes": dict(sorted(Counter(i.dtype for i in mask_infos.values() if i.decoded).items())),
        "license_files": [
            {"relative_path": r["relative_path"], "sha256": r["sha256"]} for r in sha_rows if r["file_kind"] == "license"
        ],
        "license_present": any(r["file_kind"] == "license" for r in sha_rows),
        "readme_present": any(r["file_kind"] == "readme" for r in sha_rows),
    }


def _build_quality(config, records, masks, mask_infos, orphan_masks, duplicated_ids, exact_groups, pixel_groups,
                   cross_split, issues, seen_demo, demo_training) -> dict[str, Any]:
    observed: dict[str, int] = Counter(r["relative_image_path"].rsplit("/", 1)[0] for r in records)
    observed[MASK_DIR] = len(masks)
    expected_check = {
        key: {"expected": exp, "observed": observed.get(key, 0), "ok": observed.get(key, 0) == exp}
        for key, exp in sorted(config.expected_counts.items())
    }
    anomalous = [r for r in records if r["label"] == "anomalous"]
    ratios = [r["defect_area_ratio"] for r in anomalous if r["mask_valid"]]
    n_errors = sum(1 for i in issues if i["severity"] == ERROR)

    def check(name: str, ok: bool, details: Any, warn: bool = False) -> dict[str, Any]:
        return {"name": name, "status": "pass" if ok else ("warn" if warn else "fail"), "details": details}

    mask_value_sets = sorted({tuple(sorted(set(np.unique(i.array).tolist()))) for i in mask_infos.values()
                              if i.decoded and i.array is not None and i.array.ndim == 2})
    checks = [
        check("expected_counts", all(v["ok"] for v in expected_check.values()), expected_check),
        check("all_images_decoded", all(r["image_valid"] for r in records),
              {"invalid": [r["relative_image_path"] for r in records if not r["image_valid"]]}),
        check("unique_image_ids", not duplicated_ids, {"duplicated_ids": duplicated_ids}),
        check("every_defect_has_valid_mask", all(r["mask_valid"] for r in anomalous),
              {"invalid_or_missing": [r["relative_image_path"] for r in anomalous if not r["mask_valid"]]}),
        check("no_orphan_masks", not orphan_masks, {"orphan_masks": orphan_masks}),
        check("normal_images_have_no_mask", all(not r["relative_mask_path"] for r in records if r["label"] == "normal"), {}),
        check("no_train_test_duplicates", not cross_split, {"groups": cross_split}),
        check("no_exact_duplicates", not exact_groups, {"groups": len(exact_groups)}, warn=True),
        check("no_pixel_duplicates", not pixel_groups, {"groups": len(pixel_groups)}, warn=True),
        check("consistent_dimensions", len({(r["width"], r["height"]) for r in records if r["image_valid"]}) <= 1,
              {"sizes": sorted({f"{r['width']}x{r['height']}" for r in records if r["image_valid"]})}, warn=True),
    ]
    status_fail = any(c["status"] == "fail" for c in checks) or n_errors > 0
    return {
        "schema_version": SCHEMA_VERSION,
        "dataset_name": config.dataset_name,
        "product_category": config.product_category,
        "decision": "FAIL" if status_fail else "PASS",
        "summary": {
            "n_images": len(records),
            "n_images_valid": sum(r["image_valid"] for r in records),
            "n_normal": sum(r["label"] == "normal" for r in records),
            "n_anomalous": len(anomalous),
            "n_masks": len(masks),
            "n_masks_valid": sum(1 for r in anomalous if r["mask_valid"]),
            "n_orphan_masks": len(orphan_masks),
            "n_exact_duplicate_groups": len(exact_groups),
            "n_pixel_duplicate_groups": len(pixel_groups),
            "n_train_test_duplicate_groups": len(cross_split),
            "n_issues_error": n_errors,
            "n_issues_warning": sum(1 for i in issues if i["severity"] == WARNING),
        },
        "checks": checks,
        "segmentation_readiness": {
            "ready": all(r["mask_valid"] for r in anomalous) and not orphan_masks and bool(anomalous),
            "mask_value_sets": [list(v) for v in mask_value_sets],
            "defect_area_ratio": {
                "min": round(min(ratios), 8) if ratios else None,
                "max": round(max(ratios), 8) if ratios else None,
                "mean": round(statistics.fmean(ratios), 8) if ratios else None,
                "median": round(statistics.median(ratios), 8) if ratios else None,
            },
            "defect_area_ratio_mean_by_type": {
                t: round(statistics.fmean(v), 8)
                for t, v in sorted(_group(anomalous, "defect_type", "defect_area_ratio").items()) if v
            },
        },
        "duplicates": {"exact": exact_groups, "pixel": pixel_groups, "train_test": cross_split},
        "demo_traceability": {
            "previously_seen_demo": sorted(r["image_id"] for r in records if r["previously_seen_demo"]),
            "demo_training": demo_training,
            "note": "The demo PatchCore model is not a scientific benchmark.",
        },
        "issues": issues,
    }


def _group(records, key, value) -> dict[str, list]:
    out: dict[str, list] = defaultdict(list)
    for r in records:
        if r[value] is not None and r.get("mask_valid"):
            out[r[key]].append(r[value])
    return out


# --------------------------------------------------------------------------------------------- output
def _csv_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        return repr(value)
    return str(value)


def _write_csv(path: Path, rows: list[dict[str, Any]], columns: list[str]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(columns)
        for row in rows:
            writer.writerow([_csv_value(row[c]) for c in columns])


def _write_json(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data, indent=2, sort_keys=False, ensure_ascii=False) + "\n", encoding="utf-8")


def write_outputs(result: AuditResult, output_dir: Path) -> dict[str, str]:
    import pandas as pd  # local import: only needed when writing Parquet

    output_dir.mkdir(parents=True, exist_ok=True)
    _write_csv(output_dir / "dataset_inventory.csv", result.records, MANIFEST_COLUMNS)
    frame = pd.DataFrame(result.records, columns=MANIFEST_COLUMNS).astype(
        {"width": "int32", "height": "int32", "channels": "int8", "file_size_bytes": "int64",
         "image_valid": "bool", "mask_valid": "boolean", "defect_area_ratio": "float64",
         "previously_seen_demo": "bool", "used_in_demo_training": "bool"}
    )
    frame.to_parquet(output_dir / "dataset_inventory.parquet", engine="pyarrow", index=False)
    _write_json(output_dir / "dataset_profile.json", result.profile)
    _write_json(output_dir / "dataset_quality_report.json", result.quality)
    _write_csv(output_dir / "dataset_sha256.csv", result.sha_rows, ["relative_path", "file_kind", "sha256", "file_size_bytes"])
    return {p.name: sha256_file(p) for p in sorted(output_dir.iterdir()) if p.is_file() and p.name != "audit_run_metadata.json"}


def write_run_metadata(out: Path, result: AuditResult, root_name: str, started: datetime,
                       output_hashes: dict[str, str], extra: dict[str, Any] | None = None) -> None:
    """The only non-deterministic output: timestamps, library versions and hashes of the other outputs."""
    import pandas as pd
    import PIL
    import pyarrow

    _write_json(out / "audit_run_metadata.json", {
        "tool": TOOL_NAME, "tool_version": TOOL_VERSION, "schema_version": SCHEMA_VERSION,
        "started_utc": started.isoformat(timespec="seconds"),
        "finished_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "python": platform.python_version(), "numpy": np.__version__, "pillow": PIL.__version__,
        "pandas": pd.__version__, "pyarrow": pyarrow.__version__,
        "dataset_root_name": root_name, "decision": result.quality["decision"], "output_sha256": output_hashes,
        **(extra or {}),
    })


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog=TOOL_NAME, description=__doc__.split("\n\n")[0])
    parser.add_argument("--dataset-root", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--demo-training-dir", type=Path, default=None,
                        help="Optional copy of the images used to train a demo model, matched by SHA-256.")
    args = parser.parse_args(argv)

    root, out = args.dataset_root.resolve(), args.output_dir.resolve()
    if not root.is_dir():
        print(f"error: dataset root not found: {args.dataset_root}", file=sys.stderr)
        return 2
    if out == root or root in out.parents:
        print("error: the output directory must be outside the dataset root (read-only audit)", file=sys.stderr)
        return 2

    started = datetime.now(UTC)
    result = audit_dataset(root, AuditConfig.from_file(args.config), args.demo_training_dir)
    output_hashes = write_outputs(result, out)
    write_run_metadata(out, result, root.name, started, output_hashes)
    s = result.quality["summary"]
    print(f"{result.quality['decision']}: images={s['n_images']} valid={s['n_images_valid']} masks={s['n_masks']} "
          f"masks_valid={s['n_masks_valid']} orphans={s['n_orphan_masks']} dup_groups={s['n_exact_duplicate_groups']} "
          f"errors={s['n_issues_error']} warnings={s['n_issues_warning']}")
    return 0 if result.passed else 1


if __name__ == "__main__":
    sys.exit(main())
