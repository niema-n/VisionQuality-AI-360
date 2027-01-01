# ruff: noqa: E501
"""Policy check of the GitHub Actions workflows (runs locally and in CI, standard library + PyYAML).

  python tools/ci/check_workflows.py [folder-with-.github]

Rules (each violation is printed and fails the run):
* every third-party `uses:` is pinned to a 40-character commit SHA (a trailing `# vX.Y.Z` comment names the release);
* a top-level `permissions:` block exists and grants nothing but `contents: read`; jobs may only restate that;
* checkout never persists credentials; `pull_request_target` and `workflow_run` are never used;
* no `${{ secrets.* }}` in a `run:` step (use an environment variable of the step), no untrusted `github.event.*`,
  `github.head_ref` or `github.ref_name` expansion inside `run:` (script injection);
* every job has a timeout; the manual release workflow is `workflow_dispatch` only and contains no publication or
  deployment command (push, release, publish, deploy, kubectl, terraform);
* container images used by `docker run` in a workflow are pinned by digest.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import yaml

SHA = re.compile(r"^[^@\s]+@[0-9a-f]{40}$")
UNTRUSTED = re.compile(r"\$\{\{\s*(github\.event\.|github\.head_ref|github\.ref_name|inputs\.)")
SECRET_IN_RUN = re.compile(r"\$\{\{\s*secrets\.")
PUBLISH = re.compile(r"\b(docker\s+push|docker\s+login|gh\s+release|npm\s+publish|twine\s+upload|kubectl|terraform|helm\s+(install|upgrade)|git\s+push)\b")
DOCKER_RUN = re.compile(r"docker\s+run\b([^\n]*)")
VALUE_FLAGS = {"-v", "-e", "-w", "-u", "-p", "--name", "--network", "--entrypoint", "--user", "--env", "--volume", "--workdir", "--mount", "--cpus", "--memory"}


def run_images(run: str) -> list[str]:
    """Image operand of every `docker run` line: the first token that is neither an option nor an option value."""
    found: list[str] = []
    for line in DOCKER_RUN.findall(run):
        tokens = line.split()
        index = 0
        while index < len(tokens):
            token = tokens[index]
            if token in VALUE_FLAGS:
                index += 2
                continue
            if token.startswith("-"):
                index += 1
                continue
            found.append(token.strip("\"'"))
            break
    return found


def steps(job: dict):
    yield from job.get("steps", [])


def check_file(path: Path) -> list[str]:
    problems: list[str] = []
    text = path.read_text(encoding="utf-8")
    document = yaml.safe_load(text)
    name = path.name
    triggers = document.get(True, document.get("on", {}))  # YAML 1.1 reads the key `on` as True
    trigger_names = set(triggers) if isinstance(triggers, dict) else {triggers} if isinstance(triggers, str) else set(triggers or [])
    for forbidden in ("pull_request_target", "workflow_run"):
        if forbidden in trigger_names:
            problems.append(f"{name}: trigger {forbidden} is forbidden")
    top = document.get("permissions")
    if top is None:
        problems.append(f"{name}: no top-level permissions block")
    elif top not in ({}, {"contents": "read"}):
        problems.append(f"{name}: top-level permissions must be {{}} or contents: read, got {top}")
    for job_id, job in document.get("jobs", {}).items():
        where = f"{name}:{job_id}"
        if "timeout-minutes" not in job:
            problems.append(f"{where}: no timeout-minutes")
        granted = job.get("permissions")
        if granted not in (None, {}, {"contents": "read"}):
            problems.append(f"{where}: job permissions must stay read-only, got {granted}")
        for step in steps(job):
            uses = step.get("uses")
            if uses and not uses.startswith("./") and not SHA.match(uses):
                problems.append(f"{where}: action {uses!r} is not pinned to a commit SHA")
            if uses and uses.startswith("actions/checkout") and (step.get("with") or {}).get("persist-credentials") is not False:
                problems.append(f"{where}: checkout must set persist-credentials: false")
            run = step.get("run", "")
            if run:
                if SECRET_IN_RUN.search(run):
                    problems.append(f"{where}: a secret is expanded inside run:")
                if UNTRUSTED.search(run):
                    problems.append(f"{where}: untrusted context expanded inside run: (use an env variable)")
                for image in run_images(run):
                    if "@sha256:" not in image and not image.startswith(("vq360", "$")):
                        problems.append(f"{where}: container image {image!r} is not pinned by digest")
    if "release" in name:
        if trigger_names != {"workflow_dispatch"}:
            problems.append(f"{name}: the release workflow must be workflow_dispatch only, got {sorted(map(str, trigger_names))}")
        if PUBLISH.search(re.sub(r"(?m)^\s*#.*$", "", text)):
            problems.append(f"{name}: contains a publication or deployment command")
    return problems


def main(argv: list[str]) -> int:
    root = Path(argv[0]) if argv else Path(__file__).resolve().parents[2] / ".github"
    files = sorted((root / "workflows").glob("*.y*ml"))
    if not files:
        print("no workflow found")
        return 1
    problems = [problem for file in files for problem in check_file(file)]
    dependabot = root / "dependabot.yml"
    print(f"{len(files)} workflow(s) checked" + (", dependabot configured" if dependabot.exists() else ""))
    for problem in problems:
        print("FAIL", problem)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
