# ruff: noqa: E501
"""Progressive rollout of the full profile (DEP.3B.1): stages are applied one at a time so that the Docker VM memory is not exceeded.

  python deploy/k8s/scripts/rollout.py plan [--overlay full]            # stages, declared memory requests, cumulative
  python deploy/k8s/scripts/rollout.py apply --stage 3 [--dry-run]      # applies stages 0..3 (server dry-run with --dry-run)

Stage 0 is everything that is not a workload (namespace, quota, policies, ConfigMaps, PVC, Services) plus the light profile
(MS07, portal). Later stages add one microservice family each. Written for DEP.3B.2; the real start is not done here.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys

import yaml

REPO = __import__("pathlib").Path(__file__).resolve().parents[3]
STAGES = [  # (label, regex on the resource name)
    ("0 base + light profile", None),
    ("1 MS07 authority + technical identities", r"^ms07-(authority|identities|provision-identities)$"),
    ("2 MS03 catalogue (db, MinIO, migrations, API)", r"^(ms03-(db|minio|api|migrate|object-init|initdb)|object-storage)$"),
    ("3 MS04 registry + MLflow", r"^(ms04-|mlflow)"),
    ("4 MS02 vision", r"^ms02-"),
    ("5 MS01 inspection", r"^ms01(-|$)"),
    ("6 MS05 quality + MS06 assistant", r"^(ms05-|ms06-|ollama|prefect)"),
    ("7 optional: MS03 publisher + DVC template", r"^(ms03-publisher|ms03-dvc)$"),
    ("8 optional: TLS gateway (full-gateway overlay)", r"^(gateway|portal-from-gateway)"),
]
WORKLOADS = {"Deployment", "StatefulSet", "Job"}


def render(overlay: str) -> list[dict]:
    out = subprocess.run(["kubectl", "kustomize", str(REPO / "deploy/k8s/overlays" / overlay)], capture_output=True, text=True, check=True).stdout
    return [d for d in yaml.safe_load_all(out) if d]


def stage_of(doc: dict) -> int:
    name = doc["metadata"]["name"]
    for number, (_, pattern) in enumerate(STAGES):
        if pattern and re.search(pattern, name):
            return number
    return 0


def memory_mi(doc: dict) -> float:
    if doc["kind"] not in WORKLOADS or doc["spec"].get("replicas", 1) == 0 or doc["spec"].get("suspend"):
        return 0.0
    total = 0.0
    for container in doc["spec"]["template"]["spec"]["containers"]:
        text = container.get("resources", {}).get("requests", {}).get("memory", "0Mi")
        total += float(re.sub(r"[^0-9.]", "", text)) * (1024 if text.endswith("Gi") else 1)
    return total * doc["spec"].get("replicas", 1)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("plan", "apply"))
    parser.add_argument("--overlay", default="full")
    parser.add_argument("--stage", type=int, default=0)
    parser.add_argument("--context", default="kind-vq360")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    docs = render(args.overlay)
    cumulative = 0.0
    for number, (label, _) in enumerate(STAGES):
        chosen = [d for d in docs if stage_of(d) == number]
        memory = sum(memory_mi(d) for d in chosen)
        cumulative += memory
        if args.command == "plan":
            print(f"stage {label}: {len(chosen)} objects, +{memory:.0f} Mi requested, {cumulative:.0f} Mi cumulative")
            continue
        if number > args.stage:
            break
        manifest = yaml.safe_dump_all(chosen)
        command = ["kubectl", "--context", args.context, "apply", "-f", "-", *(["--dry-run=server"] if args.dry_run else [])]
        result = subprocess.run(command, input=manifest, capture_output=True, text=True)
        print(f"stage {label}: rc={result.returncode}", result.stderr.strip()[-300:] if result.returncode else "")
        if result.returncode:
            return result.returncode
    return 0


if __name__ == "__main__":
    sys.exit(main())
