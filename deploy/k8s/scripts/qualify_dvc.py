# ruff: noqa: E501
"""Qualify DVC in the kind cluster (DEP.3B.2B): track the synthetic-disc data, push to a local remote, delete the working copy
and the cache, pull it back and compare every SHA-256. Runs in a restricted pod with the image vq360-ms03-dvc (no network, no secret).

  python deploy/k8s/scripts/qualify_dvc.py [--context kind-vq360]
"""

import argparse
import json
import subprocess
import sys

SCRIPT = r"""
set -eu
export USER=vq360 LOGNAME=vq360 HOME=/work XDG_CACHE_HOME=/work/.cache XDG_CONFIG_HOME=/work/.config DVC_NO_ANALYTICS=true DVC_SITE_CACHE_DIR=/work/site-cache DVC_GLOBAL_CONFIG_DIR=/work/.config/dvc DVC_SYSTEM_CONFIG_DIR=/work/.config/dvc-system
mkdir -p /work/repo && cd /work/repo
dvc init --no-scm
for layer in datasets silver gold; do mkdir -p $layer; cp -r /tracked/$layer/synthetic-disc $layer/; done
snapshot() { (find datasets silver gold -type f | sort | xargs sha256sum | sha256sum | cut -c1-64); }
files=$(find datasets silver gold -type f | wc -l)
before=$(snapshot)
dvc remote add -d local /work/remote
for layer in datasets silver gold; do dvc add $layer; done
dvc push
objects=$(find /work/remote -type f | wc -l)
rm -rf datasets silver gold .dvc/cache
dvc pull
after=$(snapshot)
echo "files=$files remote_objects=$objects"
echo "before=$before"
echo "after=$after"
[ "$before" = "$after" ] && echo "RESULT identical" || echo "RESULT different"
dvc --version | head -1
"""
POD = """apiVersion: v1
kind: Pod
metadata: {{name: dvc-qualification, namespace: vq360, labels: {{app: ms03-dvc, tier: job}}}}
spec:
  automountServiceAccountToken: false
  restartPolicy: Never
  securityContext: {{runAsNonRoot: true, runAsUser: 10001, runAsGroup: 10001, fsGroup: 10001, seccompProfile: {{type: RuntimeDefault}}}}
  containers:
    - name: dvc
      image: vq360-ms03-dvc:net12
      imagePullPolicy: IfNotPresent
      command: ["sh", "-c", {script}]
      securityContext: {{allowPrivilegeEscalation: false, readOnlyRootFilesystem: true, capabilities: {{drop: [ALL]}}}}
      resources: {{requests: {{cpu: 100m, memory: 128Mi}}, limits: {{cpu: "1", memory: 512Mi}}}}
      volumeMounts: [{{name: tracked, mountPath: /tracked, readOnly: true}}, {{name: work, mountPath: /work}}, {{name: tmp, mountPath: /tmp}}]
  volumes:
    - {{name: tracked, persistentVolumeClaim: {{claimName: ms03-data, readOnly: true}}}}
    - {{name: work, emptyDir: {{sizeLimit: 256Mi}}}}
    - {{name: tmp, emptyDir: {{sizeLimit: 64Mi}}}}
"""


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--context", default="kind-vq360")
    args = parser.parse_args(argv)
    kubectl = ["kubectl", "--context", args.context, "-n", "vq360"]
    subprocess.run([*kubectl, "delete", "pod", "dvc-qualification", "--ignore-not-found", "--wait=true"], capture_output=True)
    created = subprocess.run([*kubectl, "apply", "-f", "-"], input=POD.format(script=json.dumps(SCRIPT)), capture_output=True, text=True)
    if created.returncode:
        print(created.stderr[-300:])
        return 2
    subprocess.run([*kubectl, "wait", "--for=jsonpath={.status.phase}=Succeeded", "pod/dvc-qualification", "--timeout=240s"], capture_output=True)
    logs = subprocess.run([*kubectl, "logs", "dvc-qualification"], capture_output=True, text=True).stdout
    print(logs)
    subprocess.run([*kubectl, "delete", "pod", "dvc-qualification", "--wait=false"], capture_output=True)
    return 0 if "RESULT identical" in logs else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
