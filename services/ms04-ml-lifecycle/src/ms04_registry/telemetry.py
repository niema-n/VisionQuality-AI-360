# ruff: noqa: E501
"""Prometheus metrics of MS04: governance state read at scrape time from its SQLite store, refusals by stable code.

Model versions are counted by lifecycle status and by nature (industrial or qualification fixture); deployments are an
append-only table, exposed as a counter by environment and kind. No model id, product, hash or actor ever becomes a
label value. Nothing here approves, deploys or rolls back anything."""

import threading
import time
from datetime import datetime
from urllib.request import urlopen

STATUSES = {"REGISTERED", "EVALUATED", "CANDIDATE", "APPROVED", "DEPLOYED", "RETIRED"}
ENVIRONMENTS = {"staging", "production", "qualification"}
KINDS = {"select", "rollback", "selection", "deployment"}
CODES = {"separation_of_duties", "model_not_found", "invalid_request", "governance_unavailable", "insufficient_permissions",
         "invalid_access_token", "stale_generation", "conflict"}
CACHE_SECONDS = 15.0


def epoch(stamp):
    try:
        return datetime.fromisoformat(stamp).timestamp()
    except (TypeError, ValueError):
        return 0.0


class RegistryTelemetry:
    def __init__(self, registry, app, mlflow_origin: str) -> None:
        self.app, self.mlflow = app, mlflow_origin.rstrip("/")
        self._lock = threading.Lock()
        self._cached: tuple[float, dict] | None = None
        self._probe: tuple[float, float] = (0.0, 0.0)
        self.errors = registry.counter("vq360_model_governance_errors_total",
                                       "Governance refusals and failures by stable error code.", ("code",), max_series=40)
        gauge = registry.gauge_callback
        gauge("vq360_model_versions_recorded", "Model versions by lifecycle status and nature.",
              lambda: self.snapshot()["versions"], ("status", "nature"))
        gauge("vq360_model_deployments_total", "Deployment selections and rollbacks recorded, by environment and kind.",
              lambda: self.snapshot()["deployments"], ("environment", "kind"), kind="counter")
        gauge("vq360_model_last_deployment_timestamp_seconds", "Unix time of the latest deployment record by environment.",
              lambda: self.snapshot()["last"], ("environment",))
        gauge("vq360_model_tracking_up", "1 when the MLflow tracking server answers its health endpoint.", self.tracking_up)

    def snapshot(self) -> dict:
        with self._lock:
            if self._cached and time.monotonic() - self._cached[0] < CACHE_SECONDS:
                return self._cached[1]
            with self.app.state.store.connect() as db:
                versions = {(r["status"] if r["status"] in STATUSES else "other", "fixture" if r["fixture"] else "industrial"):
                            float(r["n"]) for r in db.execute(
                                "SELECT status, fixture, COUNT(*) AS n FROM versions GROUP BY status, fixture")}
                deployments = {(r["environment"] if r["environment"] in ENVIRONMENTS else "other",
                                r["kind"] if r["kind"] in KINDS else "other"): float(r["n"]) for r in db.execute(
                                    "SELECT environment, kind, COUNT(*) AS n FROM deployments GROUP BY environment, kind")}
                last = {((r["environment"] if r["environment"] in ENVIRONMENTS else "other"),): epoch(r["at"]) for r in db.execute(
                    "SELECT environment, MAX(at) AS at FROM deployments GROUP BY environment")}
            data = {"versions": versions, "deployments": deployments, "last": last}
            self._cached = (time.monotonic(), data)
            return data

    def tracking_up(self) -> float:
        with self._lock:
            if time.monotonic() - self._probe[0] < CACHE_SECONDS and self._probe[0]:
                return self._probe[1]
        try:
            with urlopen(f"{self.mlflow}/health", timeout=2) as response:  # noqa: S310 - fixed internal origin
                up = 1.0 if response.status == 200 else 0.0
        except OSError:
            up = 0.0
        with self._lock:
            self._probe = (time.monotonic(), up)
        return up
