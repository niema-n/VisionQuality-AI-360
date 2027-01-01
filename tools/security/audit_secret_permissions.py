# ruff: noqa: E501
"""DEP.3D: who can read the generated secrets and keys? Never prints a value.

  audit_secret_permissions.py ROOT [--json]

POSIX: a file is exposed when its mode lets group/other read it AND no ancestor up to ROOT (included) denies traversal
to others (0700). A 0644 file below a 0700 root is reported as `contained` (the intended design: non-root service users
read it through a bind mount, the host path is closed). Windows: ROOT must have no ACE for Everyone, Users or
Authenticated Users. Exit 1 when something is exposed.
"""

from __future__ import annotations

import json
import os
import re
import stat
import subprocess
import sys
from pathlib import Path

SECRET = re.compile(r"(secret|password|token|private|signing|\.key$|-key\.pem$|svc-)", re.I)
BROAD = ("Everyone", "Tout le monde", "BUILTIN\\Users", "BUILTIN\\Utilisateurs", "Authenticated Users", "Utilisateurs authentifiés")


def posix(root: Path) -> list[dict]:
    closed = not (root.stat().st_mode & 0o077)
    rows = []
    for path in root.rglob("*"):
        if path.is_file() and SECRET.search(path.name):
            mode = stat.S_IMODE(path.stat().st_mode)
            if mode & 0o044:
                rows.append({"path": path.relative_to(root).as_posix(), "mode": oct(mode), "status": "contained" if closed else "EXPOSED"})
    return rows


def windows(root: Path) -> list[dict]:
    out = subprocess.run(["icacls", str(root)], capture_output=True, text=True, encoding="mbcs", errors="replace").stdout
    broad = [line.strip() for line in out.splitlines() if any(name.lower() in line.lower() for name in BROAD)]
    return [{"path": ".", "mode": "ACL", "status": "EXPOSED", "aces": broad}] if broad else []


def main(argv: list[str]) -> int:
    root = Path(argv[0])
    rows = windows(root) if os.name == "nt" else posix(root)
    exposed = [r for r in rows if r["status"] == "EXPOSED"]
    if "--json" in argv:
        print(json.dumps({"root": str(root), "findings": rows}, indent=1))
    else:
        print(f"{root}: {len(rows)} readable-by-others secret file(s), {len(exposed)} exposed, {len(rows) - len(exposed)} contained")
    return 1 if exposed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
