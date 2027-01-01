# ruff: noqa: E501
"""Prepare a clean delivery folder (outside this repository) from a commit of the tracked files. Nothing is published.

  python tools/prepare_delivery.py --dest C:/path/outside/the/project [--ref HEAD]

Exports only tracked files (`git archive`: no data, models, volumes, local state or secrets), writes PROVENANCE.md (what the
snapshot is, which commit it comes from, which parts are third-party) and runs `git init` + `git add -A` + the staged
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
NOT_DELIVERED = ("docs/refactoring/l15c3c/overlays/*mvtec_ad*",)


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
            path.unlink()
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
