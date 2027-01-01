"""Prometheus security metrics of MS07.

The audit table is the append-only source of truth shared by every MS07 process, so security events are exposed as
scrape-time counters read from it (grouped by event type only: no actor, target or session identifier ever becomes a
label). Request-level refusals are counted per process by stable error code.
"""

import threading
import time

from sqlalchemy import func, select

from ms07_authentication.infrastructure.database import audit_events

EVENTS = {
    "login_failed", "login_succeeded", "refresh_rotated", "refresh_reuse_detected", "session_revoked",
    "service_token_issued", "account_disabled", "account_enabled", "role_changed", "password_changed",
}
CODES = {"unauthenticated", "forbidden", "not_found", "conflict", "rate_limited", "invalid_request",
         "storage_unavailable"}
CACHE_SECONDS = 15.0


class AuthTelemetry:
    def __init__(self, registry, engine) -> None:
        self.engine = engine
        self._lock = threading.Lock()
        self._cached: tuple[float, dict] | None = None
        self.errors = registry.counter("vq360_auth_errors_total", "Authentication API refusals by stable error code.",
                                       ("code",), allowed={"code": CODES})
        registry.gauge_callback("vq360_auth_audit_events_total", "Security audit events recorded, by event type.",
                                self.events, ("event",), kind="counter")

    def events(self) -> dict:
        with self._lock:
            if self._cached and time.monotonic() - self._cached[0] < CACHE_SECONDS:
                return self._cached[1]
            query = select(audit_events.c.event, func.count()).group_by(audit_events.c.event)
            with self.engine.connect() as connection:
                counts: dict[tuple[str], float] = {}
                for event, count in connection.execute(query):
                    key = (event if event in EVENTS else "other",)
                    counts[key] = counts.get(key, 0.0) + float(count)
            self._cached = (time.monotonic(), counts)
            return counts
