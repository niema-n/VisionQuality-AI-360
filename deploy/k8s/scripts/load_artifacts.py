# ruff: noqa: E501
"""Fill the empty artefact PVCs of the kind cluster from the LOCAL, authorised sources and verify every file (DEP.3B.2B).

Nothing is downloaded or published: weights and data are copied from folders and Docker volumes that already exist on the
workstation, through a throw-away pod per PVC that runs with the owner's UID/GID (Pod Security `restricted`). Every file is
hashed (SHA-256) on both sides and the two listings must be identical; the frozen weights are also compared with the manifest.

  python deploy/k8s/scripts/load_artifacts.py [--context kind-vq360] [--only ms02-models ms02-detector ms03-data ms04-governance mlflow-tracking mlflow-artifacts]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
NS = "vq360"
IMAGE = "vq360-ms07:net12"  # any already loaded image with tar, sha256sum and find
HELPER = "vq360-ms04-registry:net11"  # reads the Docker volumes
# pvc -> (uid of the owning service, [(source, destination inside the PVC)]); a source is a folder or `volume:<name>`
TARGETS = {
    "ms02-models": (10002, [(REPO / "evidence/ms02-l09/models", ".")]),
    "ms02-detector": (10002, [(REPO / "evidence/ms02-l15c2d/detector", ".")]),
    "ms03-data": (10001, [(REPO / "datasets/synthetic-disc", "datasets/synthetic-disc"),
                          (REPO / "evidence/ms03-l06/reports/synthetic-disc", "reports/synthetic-disc"),
                          (REPO / "evidence/l165b/silver/synthetic-disc", "silver/synthetic-disc"),
                          (REPO / "evidence/l165b/gold/synthetic-disc", "gold/synthetic-disc"),
                          (REPO / "services/ms03-data-engineering/config", "config")]),
    "ms04-governance": (10004, [("volume:vq360-l15c-bundle-ms04_governance", ".")]),
    "mlflow-tracking": (10001, [("volume:vq360-l15c-bundle-ms04_tracking", ".")]),
    "mlflow-artifacts": (10001, [("volume:vq360-l15c-bundle-ms04_artifacts", ".")]),
}
POD = """apiVersion: v1
kind: Pod
metadata: {{name: loader-{pvc}, namespace: vq360, labels: {{app: artifact-loader, tier: job}}}}
spec:
  automountServiceAccountToken: false
  restartPolicy: Never
  securityContext: {{runAsNonRoot: true, runAsUser: {uid}, runAsGroup: {uid}, fsGroup: {uid}, seccompProfile: {{type: RuntimeDefault}}}}
  containers:
    - name: c
      image: {image}
      imagePullPolicy: IfNotPresent
      command: ["sleep", "900"]
      securityContext: {{allowPrivilegeEscalation: false, readOnlyRootFilesystem: true, capabilities: {{drop: [ALL]}}}}
      resources: {{requests: {{cpu: 10m, memory: 32Mi}}, limits: {{cpu: 500m, memory: 128Mi}}}}
      volumeMounts: [{{name: v, mountPath: /dst}}]
  volumes:
    - {{name: v, persistentVolumeClaim: {{claimName: {pvc}}}}}
"""


def sh(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, **kw)


def local_hashes(folder: Path) -> dict[str, str]:
    return {"./" + p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(folder.rglob("*")) if p.is_file()}


def volume_hashes(volume: str) -> dict[str, str]:
    out = sh(["docker", "run", "--rm", "-v", f"{volume}:/s:ro", "--entrypoint", "sh", HELPER, "-c", "cd /s && find . -type f -exec sha256sum {} +"], text=True).stdout
    return {line.split(None, 1)[1].strip().lstrip("*"): line.split()[0] for line in out.splitlines() if line.strip()}


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--context", default="kind-vq360")
    parser.add_argument("--only", nargs="*", choices=sorted(TARGETS))
    args = parser.parse_args(argv)
    kubectl = ["kubectl", "--context", args.context, "-n", NS]
    failed = 0
    for pvc, (uid, sources) in TARGETS.items():
        if args.only and pvc not in args.only:
            continue
        pod = f"loader-{pvc}"
        sh([*kubectl, "delete", "pod", pod, "--ignore-not-found", "--wait=true"])
        sh([*kubectl, "apply", "-f", "-"], input=POD.format(pvc=pvc, uid=uid, image=IMAGE).encode())
        if sh([*kubectl, "wait", "--for=condition=ready", f"pod/{pod}", "--timeout=120s"]).returncode:
            print(f"FAIL {pvc}: loader pod not ready")
            failed += 1
            continue
        ok = True
        for source, destination in sources:
            dest = "/dst" if destination == "." else f"/dst/{destination}"
            sh([*kubectl, "exec", pod, "--", "mkdir", "-p", dest])
            if isinstance(source, str):
                volume = source.split(":", 1)[1]
                maker = subprocess.Popen(["docker", "run", "--rm", "-v", f"{volume}:/s:ro", "--entrypoint", "tar", HELPER, "-C", "/s", "-cf", "-", "."], stdout=subprocess.PIPE)
                expected = volume_hashes(volume)
            else:
                maker = subprocess.Popen(["tar", "-C", str(source), "-cf", "-", "."], stdout=subprocess.PIPE)
                expected = local_hashes(source)
            subprocess.run([*kubectl, "exec", "-i", pod, "--", "tar", "--no-same-owner", "--no-same-permissions", "-C", dest, "-xf", "-"], stdin=maker.stdout, capture_output=True)
            maker.wait()
            listing = sh([*kubectl, "exec", pod, "--", "sh", "-c", f"cd {dest} && find . -type f -exec sha256sum {{}} +"], text=True).stdout
            actual = {line.split(None, 1)[1].strip().lstrip("*"): line.split()[0] for line in listing.splitlines() if line.strip()}
            same = bool(expected) and actual == expected
            ok &= same
            print(f"{'OK  ' if same else 'FAIL'} {pvc}:{destination} {len(actual)}/{len(expected)} files, SHA-256 listings {'identical' if same else 'DIFFERENT'}")
        manifest = REPO / "artifacts/manifest.json"
        if pvc == "ms02-models" and manifest.exists():
            entries = {Path(a["path"]).name: a["sha256"] for a in json.loads(manifest.read_text(encoding="utf-8"))["artifacts"] if a.get("path", "") and a["path"].startswith("models/")}
            listing = sh([*kubectl, "exec", pod, "--", "sh", "-c", "cd /dst && sha256sum *"], text=True).stdout
            got = {line.split(None, 1)[1].strip().lstrip("*"): line.split()[0] for line in listing.splitlines() if line.strip()}
            matched = all(got.get(name) == digest for name, digest in entries.items() if name in got)
            print(f"{'OK  ' if matched and entries else 'FAIL'} ms02-models compared with artifacts/manifest.json ({len(entries)} entries)")
            ok &= matched and bool(entries)
        sh([*kubectl, "delete", "pod", pod, "--wait=false"])
        failed += 0 if ok else 1
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
