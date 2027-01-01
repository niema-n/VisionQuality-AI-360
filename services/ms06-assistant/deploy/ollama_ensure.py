"""Start the local Ollama server if needed, verify the qualified model digest and keep the model resident.

Idempotent and dependency free. It never downloads or pulls a model: a missing model or a digest mismatch is an
error. Ollama stays bound to 127.0.0.1; Docker Desktop containers reach it as host.docker.internal:11434.
Prints one JSON line (exit 0 = ready, 2 = not ready) so that callers can parse it.

Optional per-user logon task (no elevation), to be run by the operator, not by this script:
    schtasks /Create /TN VisionQuality-Ollama /SC ONLOGON /TR "<python> <this file>" /RL LIMITED
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

MODEL = "qwen3-vl:2b-instruct"
DIGEST = "afc393e3572c07db0bc84aa460d928a16c75f3fbb9ca9e0dccc4fbd2dafb573e"
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def call(base: str, path: str, payload: dict | None = None, timeout: float = 5.0) -> dict:
    data = None if payload is None else json.dumps(payload).encode()
    request = urllib.request.Request(base + path, data=data, headers={"Content-Type": "application/json"})
    with OPENER.open(request, timeout=timeout) as response:
        return json.loads(response.read() or b"{}")


def version(base: str) -> str | None:
    try:
        return call(base, "/api/version", timeout=3)["version"]
    except (urllib.error.URLError, OSError, KeyError, ValueError):
        return None


def executable() -> str | None:
    found = shutil.which("ollama")
    if found:
        return found
    local = os.environ.get("LOCALAPPDATA")
    candidate = Path(local, "Programs", "Ollama", "ollama.exe") if local else None
    return str(candidate) if candidate and candidate.exists() else None


def start(exe: str, keep_alive: str, log: Path) -> None:
    environment = {**os.environ, "OLLAMA_KEEP_ALIVE": keep_alive}
    flags = 0
    if os.name == "nt":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("ab") as handle:
        subprocess.Popen(
            [exe, "serve"],
            env=environment,
            stdout=handle,
            stderr=handle,
            stdin=subprocess.DEVNULL,
            creationflags=flags,
            close_fds=True,
        )


def ensure(args: argparse.Namespace) -> dict:
    base = args.url.rstrip("/")
    result: dict = {"model": args.model, "started": False}
    current = version(base)
    if current is None:
        exe = executable()
        if exe is None:
            raise RuntimeError("Ollama is not installed; nothing was downloaded")
        start(exe, args.keep_alive, Path(args.log))
        result["started"] = True
        deadline = time.monotonic() + args.start_timeout
        while current is None and time.monotonic() < deadline:
            time.sleep(0.5)
            current = version(base)
        if current is None:
            raise RuntimeError(f"Ollama did not answer on {base} within {args.start_timeout} s")
    result["version"] = current
    models = {m["name"]: m["digest"] for m in call(base, "/api/tags", timeout=10).get("models", [])}
    if args.model not in models:
        raise RuntimeError(f"Model {args.model} is not installed locally; nothing was pulled")
    if models[args.model] != args.digest:
        raise RuntimeError(f"Model {args.model} has digest {models[args.model]}, expected {args.digest}")
    result["digest_verified"] = True
    if not args.no_preload:
        began = time.monotonic()
        call(base, "/api/generate", {"model": args.model, "prompt": "", "keep_alive": args.keep_alive}, timeout=300)
        result["preload_seconds"] = round(time.monotonic() - began, 2)
        resident = [m for m in call(base, "/api/ps").get("models", []) if m["name"] == args.model]
        result["resident"] = bool(resident) and resident[0]["digest"] == args.digest
        result["resident_bytes"] = resident[0]["size"] if resident else 0
        if not result["resident"]:
            raise RuntimeError("The model is not resident after preload")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--url", default="http://127.0.0.1:11434")
    parser.add_argument("--model", default=MODEL)
    parser.add_argument("--digest", default=DIGEST)
    parser.add_argument("--keep-alive", default="30m")
    parser.add_argument("--start-timeout", type=float, default=60)
    parser.add_argument("--no-preload", action="store_true")
    parser.add_argument("--log", default=str(Path(os.environ.get("TEMP", ".")) / "ollama-serve.log"))
    args = parser.parse_args()
    try:
        print(json.dumps(ensure(args)))
        return 0
    except (RuntimeError, urllib.error.URLError, OSError, ValueError, KeyError) as error:
        print(json.dumps({"ready": False, "error": str(error)}))
        return 2


if __name__ == "__main__":
    sys.exit(main())
