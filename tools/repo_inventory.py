"""Inventory of the files inherited from Anomalib, with a proposed action and its justification. Read-only.

  python tools/repo_inventory.py [--base 338daa04] [--out docs/refactoring]
Classifies every tracked file against the reference commit: inherited_unchanged (same blob), inherited_modified (same
path, different blob), ours_new (absent from the reference). For each file it proposes an action:
  keep            ours, or an attribution the licence requires
  delete_A        no build, import or runtime dependency found: deletable as soon as the owner approves the list
  replace_B       indispensable today as a build input of the runtime base image; removable only after the replacement
                  base image is built and the non-regression checks pass
  triage_tests    inherited tests: kept for the components in use until the pinned dependency is validated
It also counts, per rule, how many of OUR files mention the group (the references that would break), and writes
inventory.csv and inventory_summary.json. Nothing is deleted or modified.
"""
# ruff: noqa: E501 (long rule table)

from __future__ import annotations

import argparse
import csv
import json
import re
import subprocess
from collections import Counter, defaultdict
from pathlib import Path

USED_TEST_PREFIXES = (
    "tests/unit/models/image/patchcore", "tests/unit/models/image/padim", "tests/unit/models/components",
    "tests/unit/models/test_feature_extractor.py", "tests/unit/models/test_model_utils.py", "tests/unit/engine",
    "tests/unit/data/utils", "tests/unit/data/validators", "tests/unit/utils/callbacks", "tests/unit/pre_processing",
    "tests/unit/post_processing", "tests/conftest.py", "tests/__init__.py", "tests/helpers", "tests/fixtures", "tests/README.md",
)  # fmt: skip

# (regex on the path, group, action, reason, regex searched in OUR files to count the references that would break)
RULES = [
    (r"^LICENSE$", "licence", "keep", "Apache-2.0 text, a legal obligation of redistribution", None),
    (
        r"^third-party-programs\.txt$",
        "licence",
        "keep",
        "third-party notices distributed with the code, an attribution obligation",
        None,
    ),
    (
        r"^(AGENTS\.md|\.gitattributes|\.gitignore|\.pre-commit-config\.yaml|\.secretscan-allow)$",
        "project",
        "keep",
        "project configuration (extended by us)",
        None,
    ),
    (
        r"^README\.md$",
        "identity",
        "replace_B",
        "upstream README; rewritten for VisionQuality AI 360 now, but pyproject `readme` and the Studio Dockerfile COPY it, so the file itself stays",
        r"README\.md",
    ),
    (
        r"^(pyproject\.toml|uv\.lock)$",
        "build",
        "replace_B",
        "package metadata and lock of Anomalib; COPY input of the base image (application/docker/Dockerfile); replaced by our own metadata with the base image",
        r"pyproject\.toml|uv\.lock",
    ),
    (r"^\.dockerignore$", "build", "replace_B", "Docker context filter of the Studio image build", None),
    (
        r"^src/anomalib/",
        "engine",
        "replace_B",
        "engine: byte-identical to PyPI anomalib 2.9.0 (528 of 528 files); loaded by MS02 through benchmark/models.py (Patchcore, Padim, Engine, ImageBatch) from the editable install of the base image",
        r"from anomalib|import anomalib|src/anomalib",
    ),
    (
        r"^application/",
        "studio",
        "replace_B",
        "Anomalib Studio (backend, UI, Dockerfile): builds anomalib-studio-cpu:baseline, whose Python environment is the runtime base of MS02 and the benchmark scripts",
        r"/app/application|application/(backend|docker|ui)|anomalib-studio",
    ),
    (r"^dev/", "dev", "replace_B", "development containers that run the upstream tests on the Studio image", r"dev/"),
    (r"^\.devcontainer/", "dev", "replace_B", "devcontainer that points to the Studio image", None),
    (
        r"^docs/source/",
        "docs_upstream",
        "delete_A",
        "Anomalib documentation site (guides, API reference, images, notebooks): obsolete for this project; nothing of ours links to it",
        r"docs/source",
    ),
    (
        r"^docs/(Makefile|make\.bat|README\.md)$",
        "docs_upstream",
        "delete_A",
        "build files of the upstream documentation site",
        None,
    ),
    (
        r"^examples/",
        "examples",
        "delete_A",
        "upstream examples, notebooks and configs; only dev/docker-compose.dev.yml mounts them (retired with dev/)",
        r"(^|[^a-z_])examples/",
    ),
    (
        r"^\.github/",
        "ci_upstream",
        "delete_A",
        "upstream workflows, release and issue templates; no workflow of ours depends on them",
        r"\.github/",
    ),
    (
        r"^\.agents/",
        "agents_upstream",
        "delete_A",
        "agent skills for contributing to Anomalib (adding a model, preparing a release, PR workflow)",
        r"\.agents/",
    ),
    (
        r"^\.(semgrep/|semgrepignore$|trufflehogignore$)",
        "ci_upstream",
        "delete_A",
        "upstream static-analysis rules for the Anomalib code base",
        None,
    ),
    (
        r"^(CHANGELOG\.md|CONTRIBUTING\.md|CODE_OF_CONDUCT\.md|GOVERNANCE\.md|MAINTAINERS\.md|SECURITY\.md|CITATION\.cff)$",
        "governance_upstream",
        "delete_A",
        "upstream governance and release history; replaced by our own files, credit moves to NOTICE",
        None,
    ),
    (
        r"^(MANIFEST\.in|tox\.ini|\.readthedocs\.yaml|\.markdownlint\.yaml)$",
        "packaging_upstream",
        "delete_A",
        "packaging, test-matrix and docs-site configuration of the upstream package",
        r"tox\.ini|MANIFEST\.in",
    ),
    (
        r"^tools/(inference|tiled_ensemble|experimental)/|^tools/benchmark_mebin\.py$",
        "tools_upstream",
        "delete_A",
        "upstream command-line examples and benchmarks; not referenced by our services",
        r"tools/(inference|tiled_ensemble|experimental|benchmark_mebin)",
    ),
]


def git(*args: str) -> str:
    return subprocess.run(["git", *args], capture_output=True, text=True, encoding="utf-8", check=True).stdout


def tree(ref: str) -> dict[str, tuple[str, int]]:
    result = {}
    for line in git("ls-tree", "-r", "-l", ref).splitlines():
        meta, path = line.split("\t", 1)
        _, _, sha, size = meta.split()
        result[path] = (sha, int(size) if size != "-" else 0)
    return result


def decide(path: str, origin: str) -> tuple[str, str, str, str | None]:
    if origin == "ours_new":
        return "ours", "keep", "written for VisionQuality AI 360", None
    if path.startswith("tests/"):
        if path.startswith(USED_TEST_PREFIXES):
            return (
                "tests_used",
                "triage_tests",
                "tests of a component in use (Patchcore, Padim, engine, feature extractor, data utilities): kept until the pinned dependency is validated",
                r"tests/",
            )
        return (
            "tests_unused",
            "delete_A",
            "upstream tests of components we do not use (other model families, video, metrics, visualisation, tiled ensemble)",
            r"tests/",
        )
    for rx, group, action, reason, refs in RULES:
        if re.search(rx, path):
            return group, action, reason, refs
    return "unclassified", "review", "inherited file not covered by a rule: review by hand", None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--base", default="338daa04")
    parser.add_argument("--out", type=Path, default=Path("docs/refactoring"))
    args = parser.parse_args()
    base, head = tree(args.base), tree("HEAD")
    rows, ours_text = [], {}
    for path, (sha, size) in sorted(head.items()):
        origin = (
            "ours_new"
            if path not in base
            else ("inherited_unchanged" if base[path][0] == sha else "inherited_modified")
        )
        group, action, reason, refs = decide(path, origin)
        rows.append(
            {
                "path": path,
                "bytes": size,
                "origin": origin,
                "group": group,
                "action": action,
                "reason": reason,
                "_refs": refs,
            }
        )
        if (
            origin != "inherited_unchanged"
            and size < 400_000
            and not path.endswith((".png", ".jpg", ".lock", ".ipynb", ".pdf"))
        ):
            try:
                ours_text[path] = Path(path).read_text(encoding="utf-8", errors="ignore")
            except OSError:
                pass
    cache: dict[str, list[str]] = {}
    for row in rows:
        refs = row.pop("_refs")
        if row["group"] not in cache and refs:
            cache[row["group"]] = [
                p
                for p, t in ours_text.items()
                if re.search(refs, t, re.M)
                and p != "README.md"
                and not p.startswith(("docs/refactoring", "tools/repo_inventory.py"))
            ]
        row["our_files_mentioning_group"] = len(cache.get(row["group"], []))
    args.out.mkdir(parents=True, exist_ok=True)
    with (args.out / "inventory.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    by_action = defaultdict(lambda: [0, 0])
    by_group = defaultdict(lambda: [0, 0])
    for r in rows:
        by_action[(r["origin"], r["action"])][0] += 1
        by_action[(r["origin"], r["action"])][1] += r["bytes"]
        by_group[(r["group"], r["action"])][0] += 1
        by_group[(r["group"], r["action"])][1] += r["bytes"]
    summary = {
        "base": args.base, "files": len(rows), "bytes": sum(r["bytes"] for r in rows),
        "origin": dict(Counter(r["origin"] for r in rows)), "deleted_since_base": [p for p in base if p not in head],
        "by_origin_action": {f"{o}|{a}": {"files": n, "bytes": s} for (o, a), (n, s) in sorted(by_action.items())},
        "by_group": {f"{g}|{a}": {"files": n, "bytes": s} for (g, a), (n, s) in sorted(by_group.items())},
        "our_files_that_mention_inherited_groups": {g: files for g, files in cache.items()},
    }  # fmt: skip
    (args.out / "inventory_summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    print(json.dumps({k: summary[k] for k in ("files", "bytes", "origin", "by_origin_action")}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
