"""Start Prefect or its worker with a file-backed Basic credential."""

import os
import sys
from pathlib import Path


def main():
    mode = sys.argv[1]
    credential = Path("/run/quality/prefect-auth").read_text(encoding="ascii").strip()
    user, delimiter, password = credential.partition(":")
    if delimiter != ":" or not user or len(password) < 32 or any(ch.isspace() for ch in credential):
        raise SystemExit("Invalid Prefect credential")
    if mode == "server":
        os.environ["PREFECT_SERVER_API_AUTH_STRING"] = credential
        os.execvp("prefect", ["prefect", "server", "start", "--host", "0.0.0.0", "--port", "4200"])
    if mode == "worker":
        os.environ["PREFECT_API_AUTH_STRING"] = credential
        os.execv(sys.executable, [sys.executable, "-m", "ms05_quality.worker"])
    raise SystemExit("Unsupported Prefect role")


if __name__ == "__main__":
    main()
