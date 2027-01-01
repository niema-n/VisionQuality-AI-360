# ruff: noqa: E501
"""Static audit of the rendered Kubernetes manifests (DEP.3B.1): security contexts, resources, probes, references, secrets.

  kubectl kustomize deploy/k8s/overlays/full | python deploy/k8s/scripts/audit_manifests.py [--profile full]

Reads the rendered YAML on stdin, prints one JSON report and exits 1 on any violation. It proves what the manifests
declare, not how the cluster behaves (that is DEP.3B.2). Needs PyYAML only.
"""

from __future__ import annotations

import json
import re
import sys

import yaml

# Secrets created outside Git by scripts/gen_secrets.py (never rendered here)
EXTERNAL_SECRETS = {"ms07-secrets", "ms03-secrets", "ms07-session-tls", "ms07-service-credentials", "ms05-prefect-auth", "gateway-tls", "ms04-secrets", "ms05-secrets", "ms06-secrets"}
WORKLOADS = {"Deployment", "StatefulSet", "Job", "DaemonSet", "CronJob"}
SENSITIVE_NAME = re.compile(r"(PASSWORD|SECRET|TOKEN|API_KEY|PRIVATE)(?!.*(_ORIGIN|_URL|_FILE|_ISSUER)$)", re.IGNORECASE)
WRITABLE_ROOT_ALLOWED = {"postgres"}  # the official image writes to its data directory layout; its volumes are explicit


def mebibytes(text: str) -> float:
    number = float(re.sub(r"[^0-9.]", "", text))
    return number * 1024 if text.endswith("Gi") else number


def cpus(text: str) -> float:
    return float(text[:-1]) / 1000 if str(text).endswith("m") else float(text)


def pod_spec(doc: dict) -> dict:
    spec = doc["spec"]
    if doc["kind"] == "CronJob":
        spec = spec["jobTemplate"]["spec"]
    return spec["template"]["spec"]


def pod_labels(doc: dict) -> dict:
    spec = doc["spec"]
    if doc["kind"] == "CronJob":
        spec = spec["jobTemplate"]["spec"]
    return spec["template"]["metadata"].get("labels", {})


def main() -> int:
    docs = [d for d in yaml.safe_load_all(sys.stdin.read()) if d]
    names = {(d["kind"], d["metadata"]["name"]) for d in docs}
    problems: list[str] = []
    counts: dict[str, int] = {}
    requests = {"cpu": 0.0, "memory": 0.0, "limit_memory": 0.0, "limit_cpu": 0.0}
    for doc in docs:
        counts[doc["kind"]] = counts.get(doc["kind"], 0) + 1
        if doc["kind"] == "Secret":
            problems.append(f"Secret object in Git render: {doc['metadata']['name']}")
        if doc["kind"] not in WORKLOADS:
            continue
        name = f"{doc['kind']}/{doc['metadata']['name']}"
        spec = pod_spec(doc)
        context = spec.get("securityContext", {})
        if not context.get("runAsNonRoot"):
            problems.append(f"{name}: runAsNonRoot missing")
        if context.get("seccompProfile", {}).get("type") != "RuntimeDefault":
            problems.append(f"{name}: seccomp RuntimeDefault missing")
        if spec.get("automountServiceAccountToken") is not False:
            problems.append(f"{name}: service account token is mounted")
        replicas = doc["spec"].get("replicas", 1)
        for container in [*spec.get("initContainers", []), *spec["containers"]]:
            label = f"{name}/{container['name']}"
            security = container.get("securityContext", {})
            if security.get("allowPrivilegeEscalation") is not False:
                problems.append(f"{label}: privilege escalation allowed")
            if security.get("capabilities", {}).get("drop") != ["ALL"]:
                problems.append(f"{label}: capabilities not dropped")
            image = container["image"]
            if image.endswith(":latest") or ":" not in image.rsplit("/", 1)[-1]:
                problems.append(f"{label}: unpinned image {image}")
            if not security.get("readOnlyRootFilesystem") and image.split(":")[0].split("/")[-1] not in WRITABLE_ROOT_ALLOWED:
                problems.append(f"{label}: writable root filesystem")
            resources = container.get("resources", {})
            if not (resources.get("requests") and resources.get("limits", {}).get("memory")):
                problems.append(f"{label}: requests/limits missing")
            elif replicas and container in spec["containers"]:
                requests["memory"] += mebibytes(resources["requests"].get("memory", "0Mi")) * replicas
                requests["limit_memory"] += mebibytes(resources["limits"]["memory"]) * replicas
                requests["limit_cpu"] += cpus(resources["limits"].get("cpu", "0")) * replicas
                requests["cpu"] += cpus(resources["requests"].get("cpu", "0")) * replicas
            for env in container.get("env", []):
                if SENSITIVE_NAME.search(env["name"]) and "value" in env and not env["name"].endswith("_FILE"):
                    problems.append(f"{label}: literal sensitive value in env {env['name']}")
            if doc["kind"] in {"Deployment", "StatefulSet"} and container.get("ports") and replicas and "readinessProbe" not in container:
                problems.append(f"{label}: no readiness probe")
        for volume in spec.get("volumes", []):
            if "secret" in volume and volume["secret"]["secretName"] not in EXTERNAL_SECRETS:
                problems.append(f"{name}: unknown secret {volume['secret']['secretName']}")
            if "configMap" in volume and ("ConfigMap", volume["configMap"]["name"]) not in names:
                problems.append(f"{name}: missing ConfigMap {volume['configMap']['name']}")
            claim = volume.get("persistentVolumeClaim", {}).get("claimName")
            if claim and ("PersistentVolumeClaim", claim) not in names:
                problems.append(f"{name}: missing PVC {claim}")
    pods = [pod_labels(d) for d in docs if d["kind"] in WORKLOADS]
    for doc in docs:
        if doc["kind"] == "Service" and doc["spec"].get("selector"):
            if not any(all(labels.get(k) == v for k, v in doc["spec"]["selector"].items()) for labels in pods):
                problems.append(f"Service/{doc['metadata']['name']}: selects no workload")
    policies = [d for d in docs if d["kind"] == "NetworkPolicy"]
    if not any(p["metadata"]["name"] == "default-deny" for p in policies):
        problems.append("NetworkPolicy default-deny missing")
    for quota in (d for d in docs if d["kind"] == "ResourceQuota"):  # steady-state replicas against the namespace quota
        hard = quota["spec"]["hard"]
        for key, used in (("requests.memory", requests["memory"]), ("limits.memory", requests["limit_memory"])):
            if used > mebibytes(hard[key]):
                problems.append(f"quota {key}: {round(used)} Mi declared > {hard[key]}")
        for key, used in (("requests.cpu", requests["cpu"]), ("limits.cpu", requests["limit_cpu"])):
            if used > cpus(hard[key]):
                problems.append(f"quota {key}: {used:.1f} declared > {hard[key]}")
        if sum(1 for d in docs if d["kind"] == "PersistentVolumeClaim") + sum(len(d["spec"].get("volumeClaimTemplates", [])) for d in docs if d["kind"] == "StatefulSet") > int(hard["persistentvolumeclaims"]):
            problems.append("quota persistentvolumeclaims exceeded")
    report = {
        "objects": sum(counts.values()), "kinds": counts,
        "declared": {k: round(v, 2) for k, v in requests.items()}, "problems": problems,
    }
    print(json.dumps(report, indent=1))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
