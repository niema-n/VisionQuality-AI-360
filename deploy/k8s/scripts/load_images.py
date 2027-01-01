# ruff: noqa: E501
"""Load the images of an overlay into the kind node, one at a time (DEP.3B.3: replaces the hand-typed loop and the manual containerd alias).

`kind load docker-image` fails with Docker's containerd image store, so each image goes through `docker save | ctr images import`.
An image pinned by digest (`name:tag@sha256:...`, e.g. the gateway's nginx) is imported under `docker.io/library/<name>@sha256:...`,
which containerd does not match with the pinned reference: this script adds the alias `docker.io/library/<name>:<tag>@sha256:...`.

    python deploy/k8s/scripts/load_images.py --overlay full-gateway [--dry-run] [--min-free-gib 8]

Nothing is loaded when the free memory is below --min-free-gib (default 8, the project floor).
"""
from __future__ import annotations

import argparse
import ctypes
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
NODE = "vq360-control-plane"


def image_refs(rendered: str) -> list[str]:
    """Distinct image references of a kustomize rendering (containers, init containers and Job templates)."""
    return sorted(set(re.findall(r"^\s*-?\s*image:\s*(\S+)\s*$", rendered, flags=re.MULTILINE)))


def alias_for(reference: str) -> tuple[str, str] | None:
    """(imported name, alias) for a digest-pinned reference, None otherwise."""
    match = re.fullmatch(r"(?P<repo>[^:@\s]+)(?::(?P<tag>[^@\s]+))?@(?P<digest>sha256:[0-9a-f]{64})", reference)
    if not match:
        return None
    repo = match["repo"] if "/" in match["repo"] else f"docker.io/library/{match['repo']}"
    repo = repo if repo.startswith("docker.io/") else f"docker.io/{repo}"
    return f"{repo}@{match['digest']}", f"{repo}:{match['tag'] or 'latest'}@{match['digest']}"


def free_gib() -> float:
    if sys.platform == "win32":
        class Status(ctypes.Structure):
            _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total", ctypes.c_ulonglong), ("avail", ctypes.c_ulonglong),
                        ("tpf", ctypes.c_ulonglong), ("apf", ctypes.c_ulonglong), ("tv", ctypes.c_ulonglong), ("av", ctypes.c_ulonglong), ("ae", ctypes.c_ulonglong)]
        status = Status(length=ctypes.sizeof(Status))
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))  # type: ignore[attr-defined]
        return status.avail / 2**30
    for line in Path("/proc/meminfo").read_text().splitlines():
        if line.startswith("MemAvailable:"):
            return int(line.split()[1]) / 2**20
    return 0.0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--overlay", default="full")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--min-free-gib", type=float, default=8.0)
    options = parser.parse_args(argv)
    rendered = subprocess.run(["kubectl", "kustomize", str(REPO / "deploy/k8s/overlays" / options.overlay)], capture_output=True, text=True, check=True).stdout
    references = image_refs(rendered)
    print(f"{len(references)} images in overlay {options.overlay}")
    for reference in references:
        if options.dry_run:
            print("would load", reference, "alias" if alias_for(reference) else "")
            continue
        if free_gib() < options.min_free_gib:
            print(f"STOP free memory {free_gib():.2f} GiB < {options.min_free_gib} GiB before {reference}")
            return 2
        saved = subprocess.Popen(["docker", "save", reference], stdout=subprocess.PIPE)
        loaded = subprocess.run(["docker", "exec", "--privileged", "-i", NODE, "ctr", "--namespace=k8s.io", "images", "import", "--digests", "--snapshotter=overlayfs", "-"],
                                stdin=saved.stdout, capture_output=True, text=True)
        saved.wait()
        if loaded.returncode or saved.returncode:
            print("FAIL", reference, loaded.stderr[-200:])
            return 1
        names = alias_for(reference)
        if names:
            tagged = subprocess.run(["docker", "exec", NODE, "ctr", "-n", "k8s.io", "images", "tag", "--force", names[0], names[1]], capture_output=True, text=True)
            if tagged.returncode:
                print("FAIL alias", reference, tagged.stderr[-200:])
                return 1
        print("loaded", reference, "(+ alias)" if names else "")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
