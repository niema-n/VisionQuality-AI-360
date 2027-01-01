# ruff: noqa: E501
"""Move the main stack's authentication network to another subnet without touching volumes or recreating the services.

  python docker/migration/auth_network.py plan  [--subnet 10.239.46.0/26]   # read-only: attached containers, aliases, overlaps
  python docker/migration/auth_network.py apply --subnet 10.239.46.0/26     # disconnect, remove, recreate through Compose, reconnect
  python docker/migration/auth_network.py apply --subnet 10.239.42.0/28 --rollback   # back to the old range (revert the Compose files first)

`apply` writes the previous state (containers, aliases) to the file given by --state (default: the system temp folder) before
changing anything; services cannot reach each other between the disconnect and the reconnect (about a minute). Volumes and
containers are never removed. Standard library only.
"""
from __future__ import annotations

import argparse
import ipaddress
import json
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DEPLOY = REPO / "services" / "visionquality-frontend" / "deploy"
NETWORK = "vq360-l15b-verify-auth"


def docker(*args: str, check: bool = True) -> str:
    result = subprocess.run(["docker", *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if check and result.returncode:
        raise SystemExit(f"docker {' '.join(args[:3])} failed: {result.stderr.strip()[:300]}")
    return result.stdout


def attached() -> list[dict]:
    info = json.loads(docker("network", "inspect", NETWORK))[0]
    rows = []
    for ident, member in info["Containers"].items():
        detail = json.loads(docker("inspect", ident))[0]
        endpoint = detail["NetworkSettings"]["Networks"][NETWORK]
        aliases = [a for a in (endpoint.get("Aliases") or []) if not ident.startswith(a)]
        rows.append({"name": member["Name"], "aliases": aliases, "ip": member["IPv4Address"]})
    return sorted(rows, key=lambda row: row["name"])


def overlaps(subnet: str) -> list[str]:
    wanted = ipaddress.ip_network(subnet)
    found = []
    for line in docker("network", "ls", "--format", "{{.Name}}").split():
        if line == NETWORK:
            continue
        for item in json.loads(docker("network", "inspect", line))[0]["IPAM"]["Config"] or []:
            other = ipaddress.ip_network(item["Subnet"])
            if other.version == wanted.version and other.overlaps(wanted):
                found.append(f"{line} {other}")
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("plan", "apply"))
    parser.add_argument("--subnet", default="10.239.46.0/26")
    parser.add_argument("--state", type=Path, default=Path(tempfile.gettempdir()) / "vq360-auth-network-before.json")
    parser.add_argument("--rollback", action="store_true", help="only labels the run; the Compose files must already declare the subnet")
    args = parser.parse_args()
    ipaddress.ip_network(args.subnet)
    rows = attached()
    conflicts = overlaps(args.subnet)
    print(json.dumps({"network": NETWORK, "target": args.subnet, "attached": len(rows), "overlaps": conflicts}))
    if conflicts:
        return 2
    if args.command == "plan":
        for row in rows:
            print(" ", row["name"], row["aliases"], row["ip"])
        return 0
    args.state.write_text(json.dumps(rows, indent=1), encoding="utf-8")
    print("state saved to", args.state)
    for row in rows:
        docker("network", "disconnect", NETWORK, row["name"])
    docker("network", "rm", NETWORK)
    sys.path.insert(0, str(DEPLOY))
    import l15c_stack  # noqa: PLC0415 - declarations of the stack (Compose files and environment)

    result = l15c_stack.up(["ms07"], wait=True)
    print({key: value.get("returncode") for key, value in result.items()})
    present = {row["name"] for row in attached()}
    for row in rows:
        if row["name"] not in present:
            command = ["network", "connect"]
            for alias in row["aliases"]:
                command += ["--alias", alias]
            docker(*command, NETWORK, row["name"])
    print(json.dumps({"after": [(r["name"], r["ip"]) for r in attached()]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
