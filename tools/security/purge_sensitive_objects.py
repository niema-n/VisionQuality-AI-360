"""Find (and optionally quarantine) unreachable loose Git objects that duplicate a sensitive local file.

Background: an accidental `git add -f` writes every added file into .git/objects. After `git reset` those blobs are
unreachable but stay on disk until a prune. A blanket `git prune` would also delete unrelated unreachable work (old
stashes and WIP commits), so this tool is targeted and defensive.

A blob is a candidate only if ALL of these hold:
  * it is a loose object file (never an object inside a pack);
  * its content equals a local, git-ignored file that looks sensitive (.state/, .secrets/, secrets/, key material,
    .env files, password / secret / token files);
  * it is NOT protected. Protected means referenced by any ref, any reflog entry, the index of the worktree, or the
    closure (commits, trees, blobs, tags) of any unreachable commit or tag, or listed by any unreachable tree.

Commands (default is a dry run that prints counts and areas, never values, and changes nothing):
  --quarantine           MOVE the candidates to .git/vq-quarantine/<stamp>/ with a manifest (reversible)
  --restore <dir>        move a quarantine back into .git/objects
  --purge <dir> --yes-irreversible   delete a quarantine for good (the only irreversible step)
Refuses to run with several worktrees, alternates, or an operation in progress. Verifies protected objects still
exist after any move and rolls the move back if not.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import zlib
from collections import Counter
from pathlib import Path

SENSITIVE = re.compile(
    r"(^|/)(\.state|\.secrets|service-secrets|secrets)/|\.(pem|key|p12|pfx|jks|kdbx|p8)$|(^|/)\.env(\.|$)"
    r"|[-_.](password|secret|token)$|id_(rsa|ed25519|ecdsa)",
    re.I,
)
SKIP = ("/.venv/", "/node_modules/", "/venv/")
IN_PROGRESS = ("index.lock", "MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply", "gc.pid")


class PurgeError(RuntimeError):
    """A safety condition failed; nothing was changed."""


def git(root: Path, *args: str, stdin: str | None = None) -> str:
    return subprocess.run(
        ["git", "-C", str(root), *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
        check=True, input=stdin,
    ).stdout  # fmt: skip


def object_ids(root: Path, *args: str) -> set[str]:
    return {line.split()[0] for line in git(root, "rev-list", "--objects", *args).splitlines() if line.strip()}


def preflight(root: Path) -> None:
    git_dir = root / ".git"
    if not git_dir.is_dir():
        raise PurgeError("not a plain repository (.git is not a directory)")
    if len([line for line in git(root, "worktree", "list").splitlines() if line.strip()]) > 1:
        raise PurgeError("several worktrees exist: their indexes cannot all be protected")
    if (git_dir / "objects" / "info" / "alternates").exists():
        raise PurgeError("object alternates are configured")
    busy = [name for name in IN_PROGRESS if (git_dir / name).exists()]
    if busy:
        raise PurgeError(f"a Git operation is in progress: {busy}")


def protected(root: Path) -> tuple[set[str], dict[str, int]]:
    """Every object that must never be touched, with a breakdown of why."""
    reasons: dict[str, int] = {}
    keep = object_ids(root, "--all", "--reflog")
    reasons["refs_and_reflogs"] = len(keep)
    index = {line.split()[1] for line in git(root, "ls-files", "--stage").splitlines() if line.strip()}
    reasons["index"] = len(index)
    keep |= index
    unreachable = git(root, "fsck", "--unreachable", "--no-reflogs", "--no-progress", "--no-dangling")
    before = len(keep)
    for line in unreachable.splitlines():
        parts = line.split()
        if len(parts) != 3 or parts[0] != "unreachable":
            continue
        kind, oid = parts[1], parts[2]
        if kind in {"commit", "tag"}:
            keep |= object_ids(root, oid)
        elif kind == "tree":
            listing = git(root, "ls-tree", "-r", "-t", oid)
            blobs = {row.split()[2] for row in listing.splitlines() if row.strip()}
            keep |= blobs | {oid}
    reasons["unreachable_commits_trees_tags_closure_additional"] = len(keep) - before
    return keep, reasons


def sensitive_files(root: Path) -> list[str]:
    ignored = git(root, "ls-files", "-o", "-i", "--exclude-standard", "-z").split("\0")
    return [f for f in ignored if f and SENSITIVE.search(f) and not any(s in f for s in SKIP) and (root / f).is_file()]


def loose_path(root: Path, oid: str) -> Path:
    return root / ".git" / "objects" / oid[:2] / oid[2:]


def plan(root: Path) -> dict:
    preflight(root)
    keep, reasons = protected(root)
    files = sensitive_files(root)
    targets: dict[str, Path] = {}
    areas: Counter = Counter()
    skipped_protected = skipped_packed = 0
    for name in files:
        oid = git(root, "hash-object", "--", name).strip()
        if oid in keep:
            skipped_protected += 1
            continue
        loose = loose_path(root, oid)
        if not loose.is_file():
            skipped_packed += 1
            continue
        if oid not in targets:
            targets[oid] = loose
        areas["/".join(name.split("/")[:3])] += 1
    return {"files": len(files), "targets": targets, "areas": areas, "protected_reasons": reasons,
            "protected_total": len(keep), "skipped_protected": skipped_protected, "skipped_not_loose": skipped_packed,
            "keep": keep}  # fmt: skip


def verify_keep(root: Path, keep: set[str]) -> list[str]:
    """Protected objects that are no longer readable (should be empty)."""
    payload = "\n".join(sorted(keep)) + "\n"
    checked = subprocess.run(
        ["git", "-C", str(root), "cat-file", "--batch-check"], input=payload, capture_output=True, text=True, check=True
    ).stdout
    return [line for line in checked.splitlines() if line.endswith("missing")]


QUARANTINE = Path(".git") / "vq-quarantine"
STAMP = re.compile(r"\d{8}T\d{6}(?:-\d+)?")
OID = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")


def quarantine_base(root: Path) -> Path:
    return root / QUARANTINE


def checked_quarantine(root: Path, given: Path) -> tuple[Path, list[str]]:
    """The only directory restore and purge may act on: `.git/vq-quarantine/<stamp>` with a valid manifest.

    Refuses anything else: other folders, parents, links or junctions, a name that is not a stamp, a missing or
    malformed manifest, object ids that are not plain hex, files that the manifest does not list, and objects whose
    content no longer hashes to their id."""
    base = quarantine_base(root)
    if not base.is_dir():
        raise PurgeError("there is no quarantine in this repository")
    lexical = Path(os.path.abspath(given))
    if os.path.realpath(lexical) != str(lexical.resolve()) or lexical.is_symlink():
        raise PurgeError("the quarantine path is a link")
    resolved = lexical.resolve(strict=False)
    if resolved.parent != base.resolve() or not STAMP.fullmatch(resolved.name):
        raise PurgeError(f"only a dated folder directly under {QUARANTINE.as_posix()} is accepted")
    if not resolved.is_dir() or os.path.realpath(resolved) != str(resolved):
        raise PurgeError("the quarantine folder is missing or a link")
    manifest = resolved / "manifest.json"
    if not manifest.is_file():
        raise PurgeError("the quarantine has no manifest.json")
    try:
        listed = json.loads(manifest.read_text(encoding="utf-8"))["objects"]
    except (OSError, ValueError, KeyError, TypeError):
        raise PurgeError("manifest.json is malformed") from None
    if not isinstance(listed, list) or not all(isinstance(o, str) and OID.fullmatch(o) for o in listed):
        raise PurgeError("manifest.json lists something that is not an object id")
    expected = {resolved / "manifest.json", *(resolved / o[:2] / o[2:] for o in listed)}
    present = {p for p in resolved.rglob("*") if p.is_file() or p.is_symlink()}
    extra = present - expected
    if extra:
        raise PurgeError(f"{len(extra)} file(s) in the quarantine are not listed in its manifest; nothing was touched")
    for path in present - {manifest}:
        if path.is_symlink() or not path.is_file():
            raise PurgeError("a quarantined object is a link")
        raw = path.read_bytes()
        oid = path.parent.name + path.name
        try:
            data = zlib.decompress(raw)
        except zlib.error:
            raise PurgeError("a quarantined object is not a valid loose object") from None
        digest = hashlib.sha256 if len(oid) == 64 else hashlib.sha1  # noqa: S324 - Git object ids, not security
        if digest(data).hexdigest() != oid or not data.startswith(b"blob "):
            raise PurgeError("a quarantined object does not hash to its id")
    return resolved, listed


def quarantine(root: Path, found: dict) -> Path:
    base = quarantine_base(root)
    base.mkdir(exist_ok=True)
    stamp = time.strftime("%Y%m%dT%H%M%S")
    target, number = base / stamp, 0
    while target.exists():
        number += 1
        target = base / f"{stamp}-{number}"
    target.mkdir()
    planned = list(found["targets"])
    (target / "manifest.json").write_text(
        json.dumps({"objects": planned, "count": len(planned)}, indent=1), encoding="utf-8"
    )
    try:
        for oid, source in found["targets"].items():
            destination = target / oid[:2] / oid[2:]
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(source), str(destination))
        broken = verify_keep(root, found["keep"])
        if broken:
            raise PurgeError(f"{len(broken)} protected objects unreadable after the move")
    except Exception:
        restore(root, target)
        raise
    return target


def restore(root: Path, directory: Path) -> int:
    folder, listed = checked_quarantine(root, directory)
    count = 0
    for oid in listed:
        source = folder / oid[:2] / oid[2:]
        if not source.is_file():
            continue
        destination = root / ".git" / "objects" / oid[:2] / oid[2:]
        if destination.exists():
            source.unlink()  # the identical object is already back
            continue
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(source), str(destination))
        count += 1
    shutil.rmtree(folder)
    return count


def purge(root: Path, directory: Path) -> int:
    """Delete the listed objects of one checked quarantine, then the quarantine folder itself."""
    folder, listed = checked_quarantine(root, directory)
    count = 0
    for oid in listed:
        path = folder / oid[:2] / oid[2:]
        if path.is_file():
            path.chmod(0o644)
            path.unlink()
            count += 1
    for sub in sorted((p for p in folder.rglob("*") if p.is_dir()), reverse=True):
        sub.rmdir()
    (folder / "manifest.json").unlink()
    folder.rmdir()
    return count


def report(found: dict) -> None:
    print(f"sensitive local files checked: {found['files']}")
    print(f"protected objects (never touched): {found['protected_total']}  {dict(found['protected_reasons'])}")
    print(f"sensitive files whose blob is protected, therefore skipped: {found['skipped_protected']}")
    print(f"sensitive files whose blob is not a loose object, therefore skipped: {found['skipped_not_loose']}")
    print(f"unprotected loose blobs equal to a sensitive file (candidates): {len(found['targets'])}")
    for area, count in sorted(found["areas"].items()):
        print(f"  {area}: {count} files")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--quarantine", action="store_true")
    parser.add_argument("--restore", type=Path)
    parser.add_argument("--purge", type=Path)
    parser.add_argument("--yes-irreversible", action="store_true")
    parser.add_argument("--repo", type=Path, default=None)
    args = parser.parse_args(argv)
    top = Path(
        subprocess.run(
            ["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=True, cwd=args.repo
        ).stdout.strip()
    )
    if args.repo is not None and top.resolve() != args.repo.resolve():
        print("refused: --repo must be the top-level folder of a repository", file=sys.stderr)
        return 2
    root = top
    try:
        if args.restore:
            print(f"restored {restore(root, args.restore)} objects")
            return 0
        if args.purge:
            if not args.yes_irreversible:
                print("refused: --purge deletes for good, add --yes-irreversible", file=sys.stderr)
                return 2
            print(f"deleted {purge(root, args.purge)} objects")
            return 0
        found = plan(root)
        report(found)
        if not args.quarantine:
            print("dry run: nothing was changed")
            return 0
        where = quarantine(root, found)
        print(f"moved {len(found['targets'])} loose objects to {where} (reversible with --restore {where})")
        return 0
    except PurgeError as error:
        print(f"refused: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    os.chdir(Path(__file__).resolve().parents[2])
    sys.exit(main(sys.argv[1:]))
