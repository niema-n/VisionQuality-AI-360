"""Validate harmonised detection sources and their partition with Pandera, before any bundle is built.

  detection_release.py --source NAME=DIR [--source ...] [--groups NAME=groups.csv] --assignments a.csv [--out r.json]
DIR is a folder written by ms02 harmonize_source.py (images/, labels/, groups.csv, provenance.csv); --groups points to
the groups file of a source that keeps it elsewhere (MVTec: groups_usable.csv) and provenance.csv is then optional. The checks reuse
MS03's Pandera approach: strict schemas for the provenance, groups, label rows and assignments tables, then the
cross-table rules a schema cannot express (every image has a label and a group, a group never crosses partitions, no
byte-identical image in two partitions, assignments only name known images). Read-only: nothing is written except the
optional JSON report, whose SHA-256 can go in a release record.
"""

import argparse
import hashlib
import json
import sys
from pathlib import Path

import pandas as pd
import pandera.pandas as pa
from pandera.errors import SchemaErrors

SPLITS = ["train", "valid", "test"]
SHA = r"^[0-9a-f]{64}$"
PROVENANCE = pa.DataFrameSchema({
    "image": pa.Column(str, unique=True),
    "source_group": pa.Column(str, pa.Check.str_length(1, 300)),
    "original_split": pa.Column(str, pa.Check.isin(SPLITS)),
}, strict=True)
GROUPS = pa.DataFrameSchema({
    "image": pa.Column(str, unique=True),
    "class": pa.Column(str, pa.Check.isin(["bolt", "nut", "screw", "washer", "empty"])),
    "sha256": pa.Column(str, pa.Check.str_matches(SHA)),
    "dhash": pa.Column(str, pa.Check.str_matches(r"^[0-9a-f]{16}$")),
    "dhash_inv": pa.Column(str, pa.Check.str_matches(r"^[0-9a-f]{16}$"), required=False),
    "group_id": pa.Column(str, pa.Check.str_length(1, 40)),
    "group_size": pa.Column(int, pa.Check.ge(1)),
    "evidence": pa.Column(str),
}, strict=True, coerce=True)
LABELS = pa.DataFrameSchema({
    "image": pa.Column(str),
    "class_id": pa.Column(int, pa.Check.isin([0, 1, 2, 3])),
    "cx": pa.Column(float, pa.Check.in_range(0, 1)),
    "cy": pa.Column(float, pa.Check.in_range(0, 1)),
    "w": pa.Column(float, pa.Check.in_range(0, 1, include_min=False)),
    "h": pa.Column(float, pa.Check.in_range(0, 1, include_min=False)),
}, strict=True, coerce=True)
ASSIGNMENTS = pa.DataFrameSchema({
    "image": pa.Column(str, unique=True),
    "split": pa.Column(str, pa.Check.isin(SPLITS)),
    "group_id": pa.Column(str, required=False),
}, strict=False)


class ReleaseError(ValueError):
    """A table breaks its schema or a cross-table rule."""


def failures(error: SchemaErrors, label: str) -> list[str]:
    cases = error.failure_cases.head(5)
    return [f"{label}: {row.column} {row.check}: {row.failure_case}" for row in cases.itertuples()]


def read_source(root: Path, groups_file: Path | None = None) -> dict[str, pd.DataFrame]:
    columns = ["image", "class_id", "cx", "cy", "w", "h"]
    rows = []
    for label in sorted((root / "labels").glob("*.txt")):
        rows += [[label.stem, *line.split()] for line in label.read_text(encoding="utf-8").splitlines() if line.strip()]
    return {
        "provenance": pd.read_csv(root / "provenance.csv", dtype=str) if (root / "provenance.csv").is_file() else None,
        "groups": pd.read_csv(groups_file or root / "groups.csv", dtype=str),
        "labels": pd.DataFrame(rows, columns=columns),
    }


def file_problems(name: str, root: Path, tables: dict[str, pd.DataFrame]) -> list[str]:
    images = list(tables["groups"]["image"])
    stems = {Path(i).stem for i in images}
    labelled = {p.stem for p in (root / "labels").glob("*.txt")}
    found = [f"{name}: {i} has no label file" for i in images if Path(i).stem not in labelled]
    found += [f"{name}: {i} has no image file" for i in images if not (root / "images" / i).is_file()]
    found += [f"{name}: label rows for unknown image {i}" for i in sorted(set(tables["labels"]["image"]) - stems)]
    return found[:5]


def validate(
    sources: dict[str, Path], assignments: pd.DataFrame, groups_files: dict[str, Path] | None = None
) -> dict:
    problems: list[str] = []
    frames = {}
    for name, root in sources.items():
        tables = read_source(root, (groups_files or {}).get(name))
        try:
            if tables["provenance"] is not None:
                PROVENANCE.validate(tables["provenance"], lazy=True)
            GROUPS.validate(tables["groups"], lazy=True)
            tables["labels"] = LABELS.validate(tables["labels"], lazy=True)
        except SchemaErrors as error:
            problems += failures(error, name)
            continue
        problems += file_problems(name, root, tables)
        groups = tables["groups"]
        frames[name] = groups.assign(key=name + "/" + groups["image"], group_id=name + ":" + groups["group_id"])
    try:
        ASSIGNMENTS.validate(assignments, lazy=True)
    except SchemaErrors as error:
        problems += failures(error, "assignments")
    if frames and not problems:
        catalogue = pd.concat(frames.values(), ignore_index=True).set_index("key")
        unknown = sorted(set(assignments["image"]) - set(catalogue.index))
        problems += [f"assignments name {len(unknown)} unknown images, for example {unknown[:3]}"] * bool(unknown)
        plain = assignments.drop(columns=["group_id"], errors="ignore")
        joined = plain.merge(catalogue, left_on="image", right_index=True)
        crossing = joined.groupby("group_id")["split"].nunique()
        problems += [f"{(crossing > 1).sum()} groups cross partitions"] * bool((crossing > 1).any())
        twins = joined.groupby("sha256")["split"].nunique()
        problems += [f"{(twins > 1).sum()} byte-identical images sit in two partitions"] * bool((twins > 1).any())
    if problems:
        raise ReleaseError("; ".join(problems))
    return {
        "sources": {name: int(len(frame)) for name, frame in frames.items()},
        "assigned": int(len(assignments)),
        "per_split": {k: int(v) for k, v in assignments["split"].value_counts().items()},
        "schemas": ["provenance (when present)", "groups", "labels", "assignments"],
        "ok": True,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--source", action="append", required=True, metavar="NAME=DIR")
    parser.add_argument("--groups", action="append", default=[], metavar="NAME=CSV")
    parser.add_argument("--assignments", type=Path, required=True)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    try:
        sources = {n: Path(d) for n, _, d in (s.partition("=") for s in args.source)}
        groups_files = {n: Path(f) for n, _, f in (g.partition("=") for g in args.groups)}
        report = validate(sources, pd.read_csv(args.assignments, dtype=str), groups_files)
    except (ReleaseError, OSError, KeyError, ValueError) as error:
        print(f"refused: {error}", file=sys.stderr)
        return 2
    text = json.dumps(report, indent=1, sort_keys=True) + "\n"
    if args.out:
        args.out.write_text(text, encoding="utf-8")
        report["report_sha256"] = hashlib.sha256(text.encode()).hexdigest()
    print(json.dumps(report, indent=1, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
