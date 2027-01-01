#!/usr/bin/env bash
# VisionQuality AI 360 - stop (Linux/macOS). Stops the containers; volumes, secrets and artifacts are kept.
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
for candidate in python3 python; do
  if command -v "$candidate" >/dev/null 2>&1 && "$candidate" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)'; then
    exec "$candidate" "$root/deploy/vq360.py" stop
  fi
done
echo "ERROR: Python 3.11 or newer was not found." >&2; exit 1
