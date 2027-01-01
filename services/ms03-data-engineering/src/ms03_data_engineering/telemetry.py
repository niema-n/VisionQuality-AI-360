"""Prometheus metrics of MS03: catalogue state read at scrape time from PostgreSQL, refusals by stable code.

Only counts grouped by a closed vocabulary (state, layer) leave the process: no dataset identifier, version hash,
path or object digest ever becomes a label value."""

import threading
import time

from sqlalchemy import text

STATES = {"transferring", "failed", "ready"}
LAYERS = {"bronze", "silver", "gold"}
CODES = {"unauthenticated", "forbidden", "not_found", "method_not_allowed", "conflict", "invalid_publication",
         "unavailable", "invalid_request", "http_error"}
CACHE_SECONDS = 15.0


class DataTelemetry:
    def __init__(self, registry, engine, catalogued: int) -> None:
        self.engine = engine
        self._lock = threading.Lock()
        self._cached: tuple[float, dict] | None = None
        self.errors = registry.counter("vq360_data_errors_total", "Refusals and failures by stable error code.",
                                       ("code",), allowed={"code": CODES | {"domain_error"}})
        gauge = registry.gauge_callback
        gauge("vq360_data_catalogued_datasets", "Datasets declared in the file catalogue.", lambda: float(catalogued))
        if engine is not None:
            gauge("vq360_data_datasets_recorded", "Datasets recorded in the PostgreSQL catalogue.",
                  lambda: self.snapshot()["datasets"])
            gauge("vq360_data_versions_recorded", "Dataset versions recorded in the catalogue.",
                  lambda: self.snapshot()["versions"])
            gauge("vq360_data_publications_recorded", "Published release layers by layer.",
                  lambda: self.snapshot()["publications"], ("layer",))
            gauge("vq360_data_operations_recorded", "Publication operations by state.",
                  lambda: self.snapshot()["operations"], ("state",))
            gauge("vq360_data_catalogue_up", "1 when the PostgreSQL catalogue answers.",
                  lambda: self.snapshot()["up"])

    def snapshot(self) -> dict:
        with self._lock:
            if self._cached and time.monotonic() - self._cached[0] < CACHE_SECONDS:
                return self._cached[1]
            with self.engine.connect() as db:
                scalar = lambda sql: float(db.execute(text(sql)).scalar() or 0)  # noqa: E731
                pairs = lambda sql, allowed: {  # noqa: E731
                    (k if k in allowed else "other",): float(n) for k, n in db.execute(text(sql))}
                data = {"datasets": scalar("SELECT COUNT(*) FROM datasets"),
                        "versions": scalar("SELECT COUNT(*) FROM dataset_versions"),
                        "publications": pairs("SELECT layer, COUNT(*) FROM publications GROUP BY layer", LAYERS),
                        "operations": pairs("SELECT state, COUNT(*) FROM operations GROUP BY state", STATES),
                        "up": 1.0}
            self._cached = (time.monotonic(), data)
            return data
