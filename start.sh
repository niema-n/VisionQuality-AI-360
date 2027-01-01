#!/usr/bin/env bash
# VisionQuality AI 360 - start (Linux/macOS). Needs Docker and Python 3.11+.
#   bash start.sh                      # demo profile
#   bash start.sh --profile full
#   bash start.sh --allow-missing-artifacts
#   bash start.sh --with-observability   # also Prometheus, Alertmanager and Grafana (optional)
#   bash start.sh doctor               # checks only
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
python_bin=""
for candidate in python3 python; do
  if command -v "$candidate" >/dev/null 2>&1 && "$candidate" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)'; then
    python_bin="$candidate"; break
  fi
done
if [ -z "$python_bin" ]; then
  echo "ERROR: Python 3.11 or newer was not found (install python3)." >&2; exit 1
fi
if [ "${1:-}" = "doctor" ]; then shift; exec "$python_bin" "$root/deploy/vq360.py" doctor "$@"; fi
exec "$python_bin" "$root/deploy/vq360.py" start "$@"
