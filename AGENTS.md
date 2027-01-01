# AGENTS.md

## Setup commands

- Manage the Python environment of the services with `uv` (each service keeps its own `pyproject.toml` and `uv.lock`; they are built inside Docker).
- The local tooling environment is `.venv-vq360` (Python 3.13, named `visionquality-ai-360`), declared by the root `pyproject.toml` and installable with `venv` + `requirements-local.lock.txt` or with Poetry; see the README. Do not use the legacy `.venv` (Anomalib).
