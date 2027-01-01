"""Prometheus text-format metrics with bounded cardinality. Standard library only.

Design rules (the metrics contract, docs/observability/metrics-contract.md):
- every metric is named ``vq360_*`` and declares its label names once; a label name that could carry an identity,
  a secret or an unbounded value (user, token, path, hash, ...) is refused at declaration;
- a label value outside a declared allow-list becomes ``other``; a value that is not a short plain token (or that
  looks like a JWT) becomes ``other``; a metric never holds more than ``max_series`` series (the excess collapses
  into one ``overflow`` series and is counted in ``vq360_metrics_series_overflow_total``);
- scrape-time callbacks never raise into the scrape (a failing callback is skipped and counted).
"""

from __future__ import annotations

import math
import re
import threading
from collections.abc import Callable, Iterable, Mapping
from typing import Any

NAME = re.compile(r"vq360_[a-z][a-z0-9_]*")
LABEL = re.compile(r"[a-z][a-z0-9_]*")
SAFE_VALUE = re.compile(r"[A-Za-z0-9_.:+/{}\-]{1,96}")
FORBIDDEN_LABELS = frozenset({
    "user", "username", "user_id", "userid", "uid", "email", "login", "subject", "sub", "token", "jti", "kid",
    "password", "secret", "key", "api_key", "ip", "client_ip", "remote_addr", "host", "path", "url", "uri", "query",
    "session", "session_id", "request_id", "trace_id", "image", "filename", "file", "sha256", "hash", "digest",
})
DEFAULT_MAX_SERIES = 200
MAX_CALLBACK_SERIES = 200
DEFAULT_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0)


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def _number(value: float) -> str:
    if math.isnan(value):
        return "NaN"
    if math.isinf(value):
        return "+Inf" if value > 0 else "-Inf"
    return str(int(value)) if value == int(value) and abs(value) < 1e15 else repr(float(value))


class Registry:
    """Holds the metrics of one process and renders them in the Prometheus text exposition format 0.0.4."""

    def __init__(self, *, enabled: bool = True) -> None:
        self.enabled = enabled  # False: every update is a no-op (used to measure the instrumentation overhead)
        self._metrics: dict[str, _Metric] = {}
        self._callbacks: dict[str, _Callback] = {}
        self._lock = threading.Lock()
        self.overflow = Counter(self, "vq360_metrics_series_overflow_total", "Label sets refused by the series cap.",
                                ("metric",), max_series=64)
        self.callback_errors = Counter(self, "vq360_metrics_collect_errors_total",
                                       "Scrape-time callbacks that failed.", ("metric",), max_series=64)

    def _add(self, metric: _Metric) -> None:
        with self._lock:
            if metric.name in self._metrics or metric.name in self._callbacks:
                raise ValueError(f"metric {metric.name} is already registered")
            self._metrics[metric.name] = metric

    def counter(self, name, help_text, labelnames=(), **kw) -> Counter:
        return Counter(self, name, help_text, labelnames, **kw)

    def gauge(self, name, help_text, labelnames=(), **kw) -> Gauge:
        return Gauge(self, name, help_text, labelnames, **kw)

    def histogram(self, name, help_text, labelnames=(), **kw) -> Histogram:
        return Histogram(self, name, help_text, labelnames, **kw)

    def gauge_callback(self, name, help_text, function, labelnames=(), *, kind="gauge") -> None:
        """A metric computed at scrape time: ``function()`` returns a number or ``{(label values...): number}``."""
        callback = _Callback(name, help_text, function, tuple(labelnames), kind)
        with self._lock:
            if name in self._metrics or name in self._callbacks:
                raise ValueError(f"metric {name} is already registered")
            self._callbacks[name] = callback

    def names(self) -> list[str]:
        with self._lock:
            return sorted([*self._metrics, *self._callbacks])

    def render(self) -> str:
        lines: list[str] = []
        with self._lock:
            # the self-monitoring counters come last so that a failure during this very scrape is already visible in it
            metrics: list[Any] = sorted([*self._metrics.values(), *self._callbacks.values()],
                                        key=lambda m: (m.name.startswith("vq360_metrics_"), m.name))
        for metric in metrics:
            try:
                lines.extend(metric.lines(self))
            except Exception:  # a scrape must never fail because of one callback
                self.callback_errors.inc(metric=metric.name)
        return "\n".join(lines) + "\n"


class _Metric:
    kind = ""

    def __init__(self, registry: Registry, name: str, help_text: str, labelnames: Iterable[str] = (), *,
                 allowed: Mapping[str, Iterable[str]] | None = None, max_series: int = DEFAULT_MAX_SERIES) -> None:
        names = tuple(labelnames)
        if not NAME.fullmatch(name):
            raise ValueError(f"invalid metric name {name!r}: expected vq360_[a-z][a-z0-9_]*")
        for label in names:
            if not LABEL.fullmatch(label) or label in FORBIDDEN_LABELS or label in ("le", "quantile", "service"):
                raise ValueError(f"label {label!r} is not allowed on {name}")
        if len(set(names)) != len(names):
            raise ValueError(f"duplicate label on {name}")
        allowed = {k: frozenset(v) for k, v in (allowed or {}).items()}
        if not set(allowed) <= set(names):
            raise ValueError(f"allow-list for an undeclared label on {name}")
        self.name, self.help, self.labelnames, self.allowed = name, help_text, names, allowed
        self.max_series = max_series
        self._lock = threading.Lock()
        self._series: dict[tuple[str, ...], Any] = {}
        self._registry = registry
        registry._add(self)

    def _key(self, labels: Mapping[str, object]) -> tuple[str, ...]:
        if set(labels) != set(self.labelnames):
            raise ValueError(f"{self.name} expects labels {self.labelnames}, got {tuple(labels)}")
        values = []
        for label in self.labelnames:
            value = str(labels[label])
            allowed = self.allowed.get(label)
            if allowed is not None:
                if value not in allowed:
                    value = "other"
            elif not SAFE_VALUE.fullmatch(value) or value.startswith("eyJ"):
                value = "other"
            values.append(value)
        key = tuple(values)
        with self._lock:
            full = key not in self._series and len(self._series) >= self.max_series
        if full:
            if self.name != "vq360_metrics_series_overflow_total":
                self._registry.overflow.inc(metric=self.name)
            key = tuple("overflow" for _ in self.labelnames)
        return key

    def _labels(self, key: tuple[str, ...], extra: str = "") -> str:
        pairs = [f'{n}="{_escape(v)}"' for n, v in zip(self.labelnames, key, strict=True)]
        if extra:
            pairs.append(extra)
        return "{" + ",".join(pairs) + "}" if pairs else ""

    def header(self) -> list[str]:
        return [f"# HELP {self.name} {_escape(self.help)}", f"# TYPE {self.name} {self.kind}"]

    def series_count(self) -> int:
        with self._lock:
            return len(self._series)


class Counter(_Metric):
    kind = "counter"

    def __init__(self, registry, name, help_text, labelnames=(), **kw) -> None:
        if not name.endswith("_total"):
            raise ValueError(f"counter {name} must end with _total")
        super().__init__(registry, name, help_text, labelnames, **kw)

    def inc(self, amount: float = 1.0, **labels) -> None:
        if amount < 0:
            raise ValueError("a counter only increases")
        if not self._registry.enabled:
            return
        key = self._key(labels)
        with self._lock:
            self._series[key] = float(self._series.get(key, 0.0)) + amount

    def value(self, **labels) -> float:
        key = self._key(labels)
        with self._lock:
            return float(self._series.get(key, 0.0))

    def lines(self, _registry) -> list[str]:
        with self._lock:
            items = sorted(self._series.items())
        return [*self.header(), *[f"{self.name}{self._labels(k)} {_number(v)}" for k, v in items]]


class Gauge(_Metric):
    kind = "gauge"

    def set(self, value: float, **labels) -> None:
        if not self._registry.enabled:
            return
        key = self._key(labels)
        with self._lock:
            self._series[key] = float(value)

    def inc(self, amount: float = 1.0, **labels) -> None:
        if not self._registry.enabled:
            return
        key = self._key(labels)
        with self._lock:
            self._series[key] = float(self._series.get(key, 0.0)) + amount

    def dec(self, amount: float = 1.0, **labels) -> None:
        self.inc(-amount, **labels)

    def value(self, **labels) -> float:
        key = self._key(labels)
        with self._lock:
            return float(self._series.get(key, 0.0))

    def lines(self, _registry) -> list[str]:
        with self._lock:
            items = sorted(self._series.items())
        return [*self.header(), *[f"{self.name}{self._labels(k)} {_number(v)}" for k, v in items]]


class Histogram(_Metric):
    kind = "histogram"

    def __init__(self, registry, name, help_text, labelnames=(), *, buckets=DEFAULT_BUCKETS, **kw) -> None:
        bounds = tuple(float(b) for b in buckets)
        if not bounds or list(bounds) != sorted(set(bounds)) or math.isinf(bounds[-1]):
            raise ValueError("buckets must be strictly increasing and finite")
        self.buckets = bounds
        super().__init__(registry, name, help_text, labelnames, **kw)

    def observe(self, value: float, **labels) -> None:
        if not self._registry.enabled:
            return
        key = self._key(labels)
        with self._lock:
            counts, total = self._series.get(key) or ([0] * len(self.buckets), [0.0, 0])
            for index, bound in enumerate(self.buckets):
                if value <= bound:
                    counts[index] += 1
                    break
            total[0] += value
            total[1] += 1
            self._series[key] = (counts, total)

    def count(self, **labels) -> int:
        key = self._key(labels)
        with self._lock:
            entry = self._series.get(key)
            return entry[1][1] if entry else 0

    def lines(self, _registry) -> list[str]:
        with self._lock:
            items = sorted((k, (list(c), list(t))) for k, (c, t) in self._series.items())
        out = self.header()
        for key, (counts, (total, count)) in items:
            running = 0
            for bound, hit in zip(self.buckets, counts, strict=True):
                running += hit
                out.append(f"{self.name}_bucket{self._labels(key, 'le=\"' + _number(bound) + '\"')} {running}")
            out.append(f"{self.name}_bucket{self._labels(key, 'le=\"+Inf\"')} {count}")
            out.append(f"{self.name}_sum{self._labels(key)} {_number(total)}")
            out.append(f"{self.name}_count{self._labels(key)} {count}")
        return out


class _Callback:
    def __init__(self, name: str, help_text: str, function: Callable, labelnames: tuple[str, ...], kind: str) -> None:
        if kind not in ("gauge", "counter") or (kind == "counter") != name.endswith("_total"):
            raise ValueError("a callback is a gauge, or a counter whose name ends with _total")
        if not NAME.fullmatch(name):
            raise ValueError(f"invalid metric name {name!r}")
        for label in labelnames:
            if not LABEL.fullmatch(label) or label in FORBIDDEN_LABELS or label in ("le", "quantile", "service"):
                raise ValueError(f"label {label!r} is not allowed on {name}")
        self.name, self.help, self.function, self.labelnames, self.kind = name, help_text, function, labelnames, kind

    def lines(self, _registry) -> list[str]:
        result = self.function()
        samples = result if isinstance(result, Mapping) else {(): result}
        out = [f"# HELP {self.name} {_escape(self.help)}", f"# TYPE {self.name} {self.kind}"]
        for key, value in sorted(samples.items(), key=lambda item: str(item[0]))[:MAX_CALLBACK_SERIES]:
            key = key if isinstance(key, tuple) else (key,)
            if len(key) != len(self.labelnames):
                raise ValueError("callback label count mismatch")
            safe = tuple(v if SAFE_VALUE.fullmatch(str(v)) and not str(v).startswith("eyJ") else "other" for v in key)
            pairs = ",".join(f'{n}="{_escape(str(v))}"' for n, v in zip(self.labelnames, safe, strict=True))
            out.append(f"{self.name}{'{' + pairs + '}' if pairs else ''} {_number(float(value))}")
        return out
