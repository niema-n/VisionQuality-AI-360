"""Scan every commit of a range on its own, so a secret added in one commit and removed in the next is still found.

Uses the same rules as the pre-commit guard (check_staged.py) on each commit's own diff against its first parent
(root commits against the empty tree): forbidden added paths and secret-shaped added lines. Reports
`commit path[:line] [rule]`, never values. Exit 1 if anything is found.

  scan_history.py <range>         e.g. 89dbc679..HEAD or main..HEAD
  scan_history.py --all           every commit reachable from any ref (slow on large histories)
Exceptions are the same exact entries of `.secretscan-allow`, read from the working tree.
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("check_staged", HERE / "check_staged.py")
guard = importlib.util.module_from_spec(SPEC)
sys.modules["check_staged"] = guard
SPEC.loader.exec_module(guard)


def run(*args: str) -> str:
    return subprocess.run(
        ["git", *args], capture_output=True, text=True, encoding="utf-8", errors="replace", check=True
    ).stdout


def commits(selector: list[str]) -> list[str]:
    return run("rev-list", "--reverse", *selector).split()


def scan_commit(commit: str, entries: list[tuple[str, str]]) -> list[tuple[str, int, str]]:
    flags = ["--root", "-r", "--diff-filter=ACMR", "-m", "--first-parent"]
    names = run("diff-tree", *flags, "--no-commit-id", "--name-only", commit).splitlines()
    findings = guard.path_findings(sorted(set(names)), entries)
    diff = run("diff-tree", *flags, "-p", "-U0", "--no-color", "--no-commit-id", commit)
    findings += guard.content_findings(diff, entries)
    return findings


def main(argv: list[str]) -> int:
    selector = ["--all"] if "--all" in argv else [a for a in argv if not a.startswith("--")]
    if not selector:
        print("usage: scan_history.py <range> | --all", file=sys.stderr)
        return 2
    root = Path(run("rev-parse", "--show-toplevel").strip())
    try:
        entries = guard.allowlist(root)
    except guard.AllowlistError as error:
        print(f"refused: {error}", file=sys.stderr)
        return 2
    scanned, bad = 0, 0
    for commit in commits(selector):
        scanned += 1
        for path, line, rule in sorted(set(scan_commit(commit, entries))):
            bad += 1
            print(f"{commit[:10]} {path}{':' + str(line) if line else ''} [{rule}]")
    print(f"{scanned} commits scanned individually, {bad} findings")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
