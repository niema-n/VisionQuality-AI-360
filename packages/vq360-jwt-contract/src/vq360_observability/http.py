"""Pure-ASGI HTTP/WebSocket instrumentation and the protected ``/metrics`` endpoint.

``install_metrics(app, service=..., version=...)`` is called at the end of ``create_app`` so that the middleware is
the outermost one (it sees every request, including the ones refused by an inner middleware).

Exposure is fail-closed: ``/metrics`` answers only when ``VQ360_METRICS_TOKEN_FILE`` names a file holding a bearer token
of at least 32 characters; otherwise the path answers 404 as if it did not exist. The token is compared in constant
time and never logged. ``VQ360_METRICS_ENABLED=false`` turns the whole instrumentation off (overhead measurements).
Route labels are route templates (``/v1/inspections/{inspection_id}``), never raw paths, so they are bounded.
"""

from __future__ import annotations

import hmac
import logging
import os
import time
from pathlib import Path

from .process import register_process_metrics
from .registry import Registry

LOG = logging.getLogger("vq360.observability")
CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"
MIN_TOKEN = 32
STATUS = frozenset(str(code) for code in (*range(200, 209), *range(300, 309), *range(400, 419), 421, 422, 423, 424,
                                          425, 426, 428, 429, 431, 451, *range(500, 512)))
LATENCY_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0, 60.0)
METHODS = frozenset({"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"})


def load_token(path: str | None) -> bytes | None:
    """The scrape token, or None (endpoint disabled) when the file is absent, unreadable or too short."""
    if not path:
        return None
    try:
        token = Path(path).read_text(encoding="utf-8").strip().encode()
    except OSError:
        LOG.warning("metrics token file unreadable: /metrics stays disabled")
        return None
    if len(token) < MIN_TOKEN:
        LOG.warning("metrics token shorter than %d characters: /metrics stays disabled", MIN_TOKEN)
        return None
    return token


class HttpMetrics:
    """The common HTTP metrics of one process (contract section 'http')."""

    def __init__(self, registry: Registry) -> None:
        self.requests = registry.counter(
            "vq360_http_requests_total", "HTTP requests by method, route template and status.",
            ("method", "route", "status"), allowed={"method": METHODS | {"other"}, "status": STATUS | {"other"}},
            max_series=400,
        )
        self.duration = registry.histogram(
            "vq360_http_request_duration_seconds", "HTTP request duration by method and route template.",
            ("method", "route"), allowed={"method": METHODS | {"other"}}, buckets=LATENCY_BUCKETS, max_series=300,
        )
        self.in_flight = registry.gauge("vq360_http_requests_in_flight", "HTTP requests being served.")
        self.websocket_active = registry.gauge("vq360_websocket_connections_active",
                                               "Open WebSocket connections by route template.", ("route",))
        self.websocket_total = registry.counter(
            "vq360_websocket_connections_total", "WebSocket connections by route template and outcome.",
            ("route", "outcome"), allowed={"outcome": {"closed", "rejected", "error"}},
        )
        self.build = registry.gauge("vq360_build_info", "Build information; the value is always 1.", ("version",))
        self.scrape_refusals = registry.counter(
            "vq360_metrics_auth_failures_total", "Refused /metrics requests (missing or wrong scrape token).")


def route_template(scope) -> str:
    route = scope.get("route")
    path = getattr(route, "path", None)
    return path if isinstance(path, str) else "unmatched"


class MetricsMiddleware:
    """Counts, times and exposes; behaves exactly like the wrapped app for every other path."""

    def __init__(self, app, *, registry: Registry, token: bytes | None = None, metrics: HttpMetrics) -> None:
        self.app, self.registry, self.token, self.metrics = app, registry, token, metrics

    async def __call__(self, scope, receive, send):
        kind = scope["type"]
        if kind == "http" and scope.get("path") == "/metrics":
            return await self.expose(scope, receive, send)
        if kind == "http":
            return await self.http(scope, receive, send)
        if kind == "websocket":
            return await self.websocket(scope, receive, send)
        return await self.app(scope, receive, send)

    async def http(self, scope, receive, send):
        started = time.perf_counter()
        status = {"code": 500}
        self.metrics.in_flight.inc()

        async def wrapped(message):
            if message["type"] == "http.response.start":
                status["code"] = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, wrapped)
        finally:
            self.metrics.in_flight.dec()
            route, method = route_template(scope), scope.get("method", "other")
            self.metrics.requests.inc(method=method, route=route, status=str(status["code"]))
            self.metrics.duration.observe(time.perf_counter() - started, method=method, route=route)

    async def websocket(self, scope, receive, send):
        outcome = {"value": "closed"}
        opened = {"yes": False}

        async def wrapped(message):
            if message["type"] == "websocket.accept":
                opened["yes"] = True
                self.metrics.websocket_active.inc(route=route_template(scope))
            elif message["type"] == "websocket.close" and not opened["yes"]:
                outcome["value"] = "rejected"
            await send(message)

        try:
            await self.app(scope, receive, wrapped)
        except Exception:
            outcome["value"] = "error"
            raise
        finally:
            route = route_template(scope)
            if opened["yes"]:
                self.metrics.websocket_active.dec(route=route)
            self.metrics.websocket_total.inc(route=route, outcome=outcome["value"])

    async def expose(self, scope, receive, send):
        async def reply(status, body=b"", headers=()):
            await send({"type": "http.response.start", "status": status, "headers": [
                (b"cache-control", b"no-store"), (b"content-length", str(len(body)).encode()), *headers]})
            await send({"type": "http.response.body", "body": body})

        if self.token is None:
            return await reply(404, b'{"code":"not_found"}', [(b"content-type", b"application/json")])
        if scope["method"] != "GET":
            return await reply(405, b"", [(b"allow", b"GET")])
        given = dict(scope["headers"]).get(b"authorization", b"")
        scheme, _, value = given.partition(b" ")
        if scheme.lower() != b"bearer" or not hmac.compare_digest(value.strip(), self.token):
            self.metrics.scrape_refusals.inc()
            return await reply(401, b'{"code":"invalid_metrics_token"}',
                               [(b"www-authenticate", b"Bearer"), (b"content-type", b"application/json")])
        body = self.registry.render().encode()
        return await reply(200, body, [(b"content-type", CONTENT_TYPE.encode())])


def metrics_enabled() -> bool:
    return os.environ.get("VQ360_METRICS_ENABLED", "true").lower() != "false"


def new_registry() -> Registry:
    """One registry per application; disabled (every update a no-op) when VQ360_METRICS_ENABLED=false."""
    return Registry(enabled=metrics_enabled())


def install_metrics(app, *, version: str, registry: Registry) -> Registry:
    """Instrument ``app`` with the common HTTP metrics and the protected /metrics endpoint.

    Call it last in ``create_app`` so that the middleware is the outermost one. Nothing is installed when the
    registry is disabled."""
    if not registry.enabled:
        return registry
    metrics = HttpMetrics(registry)
    metrics.build.set(1, version=version)
    register_process_metrics(registry)
    token = load_token(os.environ.get("VQ360_METRICS_TOKEN_FILE"))
    app.add_middleware(MetricsMiddleware, registry=registry, token=token, metrics=metrics)
    return registry
