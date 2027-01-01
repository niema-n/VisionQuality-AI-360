# ruff: noqa: E501
"""Prepare a clean delivery folder (outside this repository) from a commit of the tracked files. Nothing is published.

  python tools/prepare_delivery.py --dest C:/path/outside/the/project [--ref HEAD]

Exports only tracked files (`git archive`: no data, models, volumes, local state or secrets), writes PROVENANCE.md (what the
snapshot is, which commit it comes from, which parts are third-party), leaves out the upstream-derived Anomalib files and
the files under licences that forbid redistribution, applies the delivery-only wording edits and runs `git init` + `git add -A` + the staged
secrets guard in the new folder. It does NOT commit (the author commits with their own identity and e-mail), does NOT add a
remote and never touches this repository's history: the full history stays here as the archive of the work."""

from __future__ import annotations

import argparse
import io
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
# DEP.3D: tracked files that derive from MVTec AD images (CC BY-NC-SA 4.0: not Apache-2.0, no redistribution without the terms being confirmed)
NOT_DELIVERED = (
    "docs/refactoring/l15c3c/overlays/*mvtec_ad*",
    # L17.B.2quater: upstream-derived Anomalib files kept in the working repository (historical compatibility tests) are
    # never delivered: the public snapshot embeds no Anomalib source; the library is only the pinned PyPI dependency.
    "third_party",
    "third-party-programs.txt",
    "docker/ms02-base/run_library_tests.sh",
)
# Paths that must not exist in a snapshot (upstream application or source tree); a hit stops the preparation.
FORBIDDEN = (
    "src/anomalib",
    "application",
    "third_party",
    "third-party-programs.txt",
    "docker/ms02-base/run_library_tests.sh",
)
# Delivery-only wording, applied after extraction: (old text, new text) per file. The old text must occur exactly once,
# otherwise the preparation stops (the source file changed: review the edit instead of delivering a stale statement).
DELIVERY_EDITS: dict[str, list[tuple[str, str]]] = {
    "pyproject.toml": [
        (
            "[tool.ruff.lint.per-file-ignores]\n"
            "# Upstream Anomalib compatibility tests keep their original style (Apache-2.0, Intel "
            "Corporation).\n"
            '"third_party/anomalib/tests/**" = ["B", "E", "I", "UP", "W"]\n'
            "\n",
            "",
        ),
        ("# Upstream compatibility tests run in docker via docker/ms02-base/run_library_tests.sh.\n", ""),
    ],
    ".gitignore": [(".anomalib\n", ""), ("!third_party/anomalib/tests/**/fixtures/**\n", "")],
    ".gitattributes": [
        (
            "# Ignore *ipynb files to detect the language.\n"
            "# This is because GitHub misdetects the repo language when ipynb files are included.\n"
            "*.ipynb filter=lfs diff=lfs merge=lfs -text\n",
            "",
        ),
        ("\n.github/workflows/*.lock.yml linguist-generated=true merge=ours\n", ""),
    ],
    "AGENTS.md": [("Do not use the legacy `.venv` (Anomalib).", "Do not use a legacy `.venv`.")],
    "README.md": [
        (
            "Son code source n'est plus dans ce dépôt (l'historique Git le conserve). Voir [NOTICE](NOTICE) et "
            "`third-party-programs.txt`.",
            "Son code source n'est pas dans ce dépôt : il est installé depuis PyPI dans l'image de base. Voir "
            "[NOTICE](NOTICE) et [PROVENANCE.md](PROVENANCE.md).",
        ),
        (
            "- **Matériel tiers dans le dépôt** : `third_party/anomalib/` (tests de compatibilité d'Anomalib, "
            "Apache-2.0) est isolé du produit ; voir [NOTICE](NOTICE).",
            "- **Provenance** : ce dépôt est un instantané de livraison à historique propre ; aucun fichier "
            "d'Anomalib n'y est embarqué. Voir [PROVENANCE.md](PROVENANCE.md).",
        ),
    ],
    "docs/pedagogical-compliance.md": [
        ("`docker/isolated/up.sh`, `docker/ms02-base/run_library_tests.sh`.", "`docker/isolated/up.sh`."),
        (
            " et les tests de compatibilité Anomalib isolés dans `third_party/anomalib/`.",
            ". Les tests de compatibilité d'Anomalib, hérités du projet d'origine, ne sont "
            "plus dans ce dépôt de livraison.",
        ),
    ],
    "NOTICE": [
        (
            "Anomalib\n"
            "  Copyright (C) 2022-2026 Intel Corporation and contributors (OpenVINO Toolkit)\n"
            "  Licensed under the Apache License, Version 2.0\n"
            "  https://github.com/open-edge-platform/anomalib\n"
            "  Use: anomaly-detection library (PatchCore, PaDiM), installed from PyPI as the pinned dependency\n"
            "  anomalib==2.9.0 in docker/ms02-base. Anomalib is not an original work of this project and its source "
            "is no\n"
            '  longer embedded in this repository (removed from the tree in the "phase B" refactoring; the full '
            "history keeps it).\n"
            "  Files derived from upstream Anomalib that remain here, with their copyright headers intact "
            "(Apache-2.0,\n"
            "  Intel Corporation): third_party/anomalib/tests/ (compatibility tests run against the pinned library) "
            "and\n"
            "  third_party/anomalib/examples/configs/model/ (model configuration files read by one of those tests). "
            "They are not part\n"
            "  of the VisionQuality AI 360 product and are isolated in third_party/anomalib/ (see its README.md).\n"
            "\n"
            "Further third-party programs and their notices: see third-party-programs.txt (a file inherited from "
            "the Anomalib\n"
            "distribution and kept unchanged: it lists the third-party programs of that distribution, not of this "
            "platform).\n"
            "\n",
            "Anomalib\n"
            "  Copyright (C) 2022-2026 Intel Corporation and contributors (OpenVINO Toolkit)\n"
            "  Licensed under the Apache License, Version 2.0\n"
            "  https://github.com/open-edge-platform/anomalib\n"
            "  Use: anomaly-detection library (PatchCore, PaDiM), installed from PyPI as the pinned dependency\n"
            "  anomalib==2.9.0 in docker/ms02-base. Anomalib is not an original work of this project. No Anomalib "
            "source\n"
            "  file is embedded in this repository: the project it started from (an Anomalib application) was "
            "replaced by the\n"
            "  seven VisionQuality AI 360 microservices, and the last upstream-derived test files were removed from "
            "this\n"
            "  delivery snapshot. The public history of this repository is its own and does not contain the "
            "upstream history,\n"
            "  which remains available in the upstream project (link above) and in the author's working "
            "repository.\n"
            "\n",
        )
    ],
}

# L17.B.2quinquies: the public README points to the public repository and no longer speaks of the private repository or of the
# former Anomalib virtual environment of the author's machine.
DELIVERY_EDITS["README.md"] += [
    (
        "git clone <url-du-dépôt-privé>\ncd VisionQuality-AI-360\n.\\start.ps1",
        "git clone https://github.com/niema-n/VisionQuality-AI-360.git\ncd VisionQuality-AI-360\n.\\start.ps1",
    ),
    (
        "git clone <url-du-dépôt-privé>\ncd VisionQuality-AI-360\nbash start.sh",
        "git clone https://github.com/niema-n/VisionQuality-AI-360.git\ncd VisionQuality-AI-360\nbash start.sh",
    ),
    (
        "3. **Ancien `.venv` (Anomalib)** : hérité, vide de paquets, **à ne plus utiliser** ; il peut être supprimé par son propriétaire une fois le nouvel environnement validé.",
        "3. **Un dossier `.venv` préexistant** n'est pas utilisé par le projet : n'utilisez que `.venv-vq360`.",
    ),
    (
        "Poetry réutiliserait un dossier `.venv` (l'ancien environnement Anomalib s'il existe).",
        "Poetry réutiliserait un éventuel dossier `.venv` existant.",
    ),
    (
        "si un ancien choix `anomalib` est mémorisé par votre espace de travail.",
        "si un ancien choix est mémorisé par votre espace de travail.",
    ),
    ("exécutés sur GitHub dans le dépôt privé de livraison :", "exécutés sur GitHub dans le dépôt de livraison :"),
    ("(dépôt privé de livraison)", "(dépôt de livraison)"),
]


def remove(path: Path) -> None:
    if path.is_dir():
        shutil.rmtree(path, onerror=lambda f, p, _: (Path(p).chmod(0o700), f(p)))
    elif path.exists():
        path.unlink()


def apply_delivery_edits(dest: Path, edits: dict[str, list[tuple[str, str]]] | None = None) -> None:
    for name, pairs in (DELIVERY_EDITS if edits is None else edits).items():
        target = dest / name
        text = target.read_text(encoding="utf-8").replace("\r\n", "\n")
        for old, new in pairs:
            if text.count(old) != 1:
                raise SystemExit(
                    f"delivery edit no longer applies to {name}: {old[:60]!r} found {text.count(old)} times"
                )
            text = text.replace(old, new)
        target.write_text(text, encoding="utf-8", newline="\n")


def residues(dest: Path) -> list[str]:
    """Upstream vestiges present in a snapshot (must be empty)."""
    return sorted(name for name in FORBIDDEN if (dest / name).exists())


def git(*args: str, cwd: Path = REPO, binary: bool = False):
    result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, check=True)
    return result.stdout if binary else result.stdout.decode("utf-8", "replace").strip()


def refreshable(dest: Path) -> bool:
    """A folder this tool prepared and nobody committed in: it has PROVENANCE.md and a git repository without commits."""
    if not (dest / "PROVENANCE.md").is_file() or not (dest / ".git").is_dir():
        return False
    return subprocess.run(["git", "rev-parse", "--verify", "-q", "HEAD"], cwd=dest, capture_output=True).returncode != 0


def refusal(dest: Path, refresh: bool = False) -> str | None:
    """Why this destination is not acceptable, or None."""
    dest = dest.resolve()
    if dest == REPO or REPO in dest.parents or dest in REPO.parents:
        return "the destination must be outside the project folder (and not a parent of it)"
    if dest.exists() and any(dest.iterdir()):
        if refresh and refreshable(dest):
            return None
        return "the destination exists and is not empty (--refresh only replaces an uncommitted snapshot of this tool)"
    return None


def provenance(ref_commit: str, files: int) -> str:
    return f"""# Provenance of this snapshot

VisionQuality AI 360 is an academic project developed by its author. This repository is a **delivery snapshot** of the
tracked files of the author's working repository. It was generated from commit `{ref_commit}` ({files} files) and then
synchronised with later development commits (each synchronisation commit names the development commit it comes from).
The working repository, with the complete history of the work, is kept by the author as the archive; this snapshot
deliberately starts a new history (only the author's snapshot commits) and does not claim, replace or rewrite it.

Origin of the project: the author's working repository started from a copy of the open-source Anomalib application
(Apache-2.0, Intel Corporation and contributors) and was then refactored into seven independent microservices. The
upstream history is therefore in the author's working repository and in the upstream project, **not in this
repository**. The contributions of this project are the seven services, the portal, the deployment and security tooling and
the documentation; they are described in `README.md` and `docs/technical/`.

Third-party material (not original work of this project):
- **Anomalib** (Apache-2.0, Intel Corporation and contributors): used only as the pinned PyPI dependency
  `anomalib==2.9.0` (`docker/ms02-base`). No Anomalib source file is embedded in this repository; the attribution is kept
  in `LICENSE` and `NOTICE`. Earlier reports in `docs/refactoring/` mention upstream-derived compatibility tests
  that existed in previous snapshots; they were removed from this snapshot.
- Other libraries and datasets keep their own licences (`NOTICE`, `docs/l15c-source-qualification.md`).

Documentation paths use generic markers (`<repo>`, `<backups>`, `<clean-clone>`, `<temp>`): no personal folder or
e-mail is recorded.

Not included: images derived from MVTec AD (`docs/refactoring/l15c3c/overlays/*mvtec_ad*`, CC BY-NC-SA 4.0), datasets, model weights, MLflow/PostgreSQL data, Docker volumes, secrets, local state (`.vq360/`), experiment
evidence (`evidence/`, kept in the author's archive repository). Weights derived
from MVTec AD are not redistributable until MVTec confirms the terms (`docs/refactoring/models-and-redistribution.md`).
"""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--dest", type=Path, required=True)
    parser.add_argument("--ref", default="HEAD")
    parser.add_argument("--refresh", action="store_true", help="replace a previous uncommitted snapshot of this tool")
    args = parser.parse_args()
    problem = refusal(args.dest, args.refresh)
    if problem:
        print(f"refused: {problem}", file=sys.stderr)
        return 2
    commit = git("rev-parse", "--short", args.ref)
    archive = git("archive", "--format=tar", args.ref, binary=True)
    if args.dest.exists() and any(args.dest.iterdir()):
        shutil.rmtree(args.dest, onerror=lambda f, p, _: (Path(p).chmod(0o700), f(p)))  # only reached when refreshable
    args.dest.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        tar.extractall(args.dest, filter="data")
    for pattern in NOT_DELIVERED:
        for path in args.dest.glob(pattern):
            remove(path)
    apply_delivery_edits(args.dest)
    left = residues(args.dest)
    if left:
        print(f"refused: upstream vestiges left in the snapshot: {left}", file=sys.stderr)
        return 3
    git("init", "-q", "-b", "main", cwd=args.dest)
    git("add", "-A", cwd=args.dest)
    git("clean", "-fdXq", cwd=args.dest)  # the snapshot folder is exactly what will be committed: drop ignored files
    files = sum(1 for p in args.dest.rglob("*") if p.is_file() and ".git" not in p.parts) + 1
    (args.dest / "PROVENANCE.md").write_text(provenance(commit, files), encoding="utf-8", newline="\n")
    git("add", "-A", cwd=args.dest)
    guard = subprocess.run([sys.executable, str(REPO / "tools/security/check_staged.py")], cwd=args.dest)
    print(
        f"prepared {args.dest} from {commit}: {files} files; staged secrets guard exit {guard.returncode}; not committed"
    )
    return guard.returncode


if __name__ == "__main__":
    sys.exit(main())
