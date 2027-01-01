# ruff: noqa: E501
"""Prove that the main stack no longer uses the Anomalib Studio environment (read-only audit).

  python docker/migration/architecture_audit.py [output.json]

For every running container of the main projects: image, entrypoint and command, mounts, environment names and values that
would reveal Studio (`/app/application`, `anomalib-studio`, `.venv/bin/python`), and for MS02 the Python interpreter, the
installed `anomalib` distribution (version, location) and the absence of `/app/src`, `/app/application`. Also lists every
image in use and confirms none derives from the Studio image. No environment value that could be a secret is printed.
"""

import json
import os
import re
import subprocess
import sys

PREFIXES = ("vq360-l15b-verify-", "vq360-l15c-")
STUDIO = re.compile(r"anomalib-studio|/app/application|application/backend|\.venv/bin/python|src/anomalib")


def run(command, **kwargs):
    return subprocess.run(
        command, capture_output=True, text=True, env={**os.environ, "MSYS_NO_PATHCONV": "1"}, **kwargs
    )


def main() -> int:
    names = [n for n in run(["docker", "ps", "--format", "{{.Names}}"]).stdout.split() if n.startswith(PREFIXES)]
    report = {"containers": {}, "violations": []}
    studio_image = run(
        ["docker", "image", "inspect", "anomalib-studio-cpu:baseline", "--format", "{{.Id}}"]
    ).stdout.strip()
    for name in names:
        info = json.loads(run(["docker", "inspect", name]).stdout)[0]
        image = info["Config"]["Image"]
        history = run(["docker", "history", "--no-trunc", "-q", image]).stdout.split()
        derived = bool(studio_image) and studio_image in history
        text = json.dumps(
            {
                "entrypoint": info["Config"].get("Entrypoint"),
                "cmd": info["Config"].get("Cmd"),
                "mounts": [m.get("Source", "") + ">" + m["Destination"] for m in info["Mounts"]],
                "env_names": [e.split("=", 1)[0] for e in info["Config"].get("Env", [])],
                "env_paths": [
                    e for e in info["Config"].get("Env", []) if e.startswith(("PATH=", "PYTHONPATH=", "VIRTUAL_ENV="))
                ],
                "health": (info["Config"].get("Healthcheck") or {}).get("Test"),
            }
        )
        hits = sorted(set(STUDIO.findall(text)))
        entry = {
            "image": image,
            "derived_from_studio_image": derived,
            "restart_policy": info["HostConfig"]["RestartPolicy"]["Name"],
            "restart_count": info["RestartCount"],
            "studio_markers": hits,
            "has_healthcheck": bool(info["Config"].get("Healthcheck")),
        }
        report["containers"][name] = entry
        if derived or hits:
            report["violations"].append(name)
    ms02 = "vq360-l15c-ms02-api-1"
    probe = run(
        [
            "docker",
            "exec",
            ms02,
            "python",
            "-c",
            "import sys, importlib.metadata as m, pathlib, anomalib; d = m.distribution('anomalib');"
            "print(sys.executable, sys.version.split()[0], d.version, pathlib.Path(anomalib.__file__).parent.as_posix(),"
            "[p for p in ('/app/src', '/app/application', '/app/.venv') if pathlib.Path(p).exists()])",
        ]
    )
    report["ms02_runtime"] = probe.stdout.strip() or probe.stderr.strip()[-200:]
    images = sorted({v["image"] for v in report["containers"].values()})
    report["images_in_use"] = images
    report["local_images_not_net6"] = [
        i for i in images if i.startswith(("vq360", "visionquality360")) and not i.endswith((":net6", ":l15b"))
    ]
    out = json.dumps(report, indent=1)
    if len(sys.argv) > 1:
        open(sys.argv[1], "w", encoding="utf-8").write(out)
    print(out)
    return 1 if report["violations"] else 0


if __name__ == "__main__":
    sys.exit(main())
