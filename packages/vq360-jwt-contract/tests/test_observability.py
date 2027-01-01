"""Metrics library contract: exposition format, bounded cardinality, forbidden labels, protected /metrics."""

import asyncio

import pytest
from vq360_observability import Registry
from vq360_observability.http import HttpMetrics, MetricsMiddleware, install_metrics, load_token, new_registry
from vq360_observability.registry import FORBIDDEN_LABELS

TOKEN = "t" * 40


def test_counter_gauge_histogram_render():
    reg = Registry()
    reg.counter("vq360_demo_total", "demo", ("kind",)).inc(2, kind="a")
    reg.gauge("vq360_level", "level").set(3)
    hist = reg.histogram("vq360_lat_seconds", "lat", ("route",), buckets=(0.1, 1.0))
    for value in (0.05, 0.5, 5.0):
        hist.observe(value, route="/x")
    text = reg.render()
    assert 'vq360_demo_total{kind="a"} 2' in text
    assert "vq360_level 3" in text
    assert 'vq360_lat_seconds_bucket{route="/x",le="0.1"} 1' in text
    assert 'vq360_lat_seconds_bucket{route="/x",le="1"} 2' in text
    assert 'vq360_lat_seconds_bucket{route="/x",le="+Inf"} 3' in text
    assert 'vq360_lat_seconds_count{route="/x"} 3' in text
    assert text.endswith("\n")


@pytest.mark.parametrize("label", sorted(FORBIDDEN_LABELS) + ["service", "le", "Bad", "9x"])
def test_forbidden_labels_are_refused_at_declaration(label):
    with pytest.raises(ValueError):
        Registry().counter("vq360_x_total", "x", (label,))


def test_names_must_follow_the_contract():
    reg = Registry()
    for bad in ("demo_total", "vq360_Bad_total", "vq360_x"):
        with pytest.raises(ValueError):
            reg.counter(bad, "x")
    with pytest.raises(ValueError):
        reg.counter("vq360_a_total", "a").inc(-1)
    reg.counter("vq360_b_total", "b")
    with pytest.raises(ValueError):
        reg.counter("vq360_b_total", "b")


def test_allow_list_and_unsafe_values_collapse_to_other():
    reg = Registry()
    counter = reg.counter("vq360_d_total", "d", ("decision", "route"), allowed={"decision": {"accept", "reject"}})
    counter.inc(decision="accept", route="/v1/x/{id}")
    counter.inc(decision="hacker", route="/v1/x/{id}")
    counter.inc(decision="reject", route="eyJhbGciOiJSUzI1NiJ9." + "a" * 80)
    counter.inc(decision="reject", route='a"b\nc')
    text = reg.render()
    assert 'decision="other"' in text and "eyJ" not in text and "\nc" not in text.replace("\n#", "")
    assert 'vq360_d_total{decision="reject",route="other"} 2' in text


def test_series_cap_collapses_the_excess_and_counts_it():
    reg = Registry()
    counter = reg.counter("vq360_c_total", "c", ("route",), max_series=3)
    for index in range(10):
        counter.inc(route=f"/r{index}")
    assert counter.series_count() == 4  # 3 distinct + the overflow series
    assert 'vq360_c_total{route="overflow"} 7' in reg.render()
    assert 'vq360_metrics_series_overflow_total{metric="vq360_c_total"} 7' in reg.render()


def test_failing_callback_never_breaks_the_scrape():
    reg = Registry()
    reg.gauge_callback("vq360_bad", "bad", lambda: 1 / 0)
    reg.gauge_callback("vq360_ok", "ok", lambda: 1)
    text = reg.render()
    assert "vq360_ok 1" in text and "# TYPE vq360_bad" not in text
    assert 'vq360_metrics_collect_errors_total{metric="vq360_bad"} 1' in text


def test_load_token_is_fail_closed(tmp_path):
    assert load_token(None) is None and load_token(str(tmp_path / "missing")) is None
    short = tmp_path / "short"
    short.write_text("abc")
    assert load_token(str(short)) is None
    good = tmp_path / "good"
    good.write_text(TOKEN + "\n")
    assert load_token(str(good)) == TOKEN.encode()


async def call(app, method="GET", path="/metrics", headers=()):
    sent = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    scope = {"type": "http", "method": method, "path": path, "headers": [(k.encode(), v.encode()) for k, v in headers]}
    await app(scope, receive, send)
    return sent[0]["status"], b"".join(m.get("body", b"") for m in sent[1:]), dict(sent[0]["headers"])


def make(token=b"t" * 40, app=None):
    reg = Registry()

    async def inner(scope, receive, send):
        route = type("R", (), {"path": "/v1/items/{item_id}"})()
        scope["route"] = route
        status = 500 if scope["path"] == "/boom" else 200
        await send({"type": "http.response.start", "status": status, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    return reg, MetricsMiddleware(app or inner, registry=reg, token=token, metrics=HttpMetrics(reg))


def test_metrics_endpoint_requires_the_bearer_token():
    _reg, app = make()
    assert asyncio.run(call(app))[0] == 401
    assert asyncio.run(call(app, headers=[("authorization", "Bearer wrong")]))[0] == 401
    assert asyncio.run(call(app, headers=[("authorization", f"Basic {TOKEN}")]))[0] == 401
    assert asyncio.run(call(app, method="POST", headers=[("authorization", f"Bearer {TOKEN}")]))[0] == 405
    status, body, headers = asyncio.run(call(app, headers=[("authorization", f"Bearer {TOKEN}")]))
    assert status == 200 and headers[b"cache-control"] == b"no-store" and b"vq360_http_requests_in_flight" in body
    assert b"vq360_metrics_auth_failures_total 3" in body  # no header, wrong token, wrong scheme


def test_metrics_endpoint_is_absent_without_a_token():
    _reg, app = make(token=None)
    assert asyncio.run(call(app, headers=[("authorization", f"Bearer {TOKEN}")]))[0] == 404


def test_requests_are_counted_by_route_template_not_by_raw_path():
    reg, app = make()
    for path in ("/v1/items/1", "/v1/items/2", "/v1/items/secret-value", "/boom"):
        asyncio.run(call(app, path=path))
    text = reg.render()
    assert 'vq360_http_requests_total{method="GET",route="/v1/items/{item_id}",status="200"} 3' in text
    assert 'status="500"} 1' in text
    assert "secret-value" not in text and "vq360_http_requests_in_flight 0" in text
    assert 'vq360_http_request_duration_seconds_count{method="GET",route="/v1/items/{item_id}"} 4' in text


def test_exception_in_the_app_is_counted_as_500_and_in_flight_returns_to_zero():
    async def failing(scope, receive, send):
        raise RuntimeError("boom")

    reg, app = make(app=failing)
    with pytest.raises(RuntimeError):
        asyncio.run(call(app, path="/x"))
    text = reg.render()
    assert 'route="unmatched",status="500"} 1' in text and "vq360_http_requests_in_flight 0" in text


def test_install_metrics_can_be_disabled(monkeypatch):
    class App:
        added = 0

        def add_middleware(self, *a, **k):
            App.added += 1

    monkeypatch.setenv("VQ360_METRICS_ENABLED", "false")
    off = new_registry()
    counter = off.counter("vq360_z_total", "z")
    counter.inc()
    install_metrics(App(), version="1", registry=off)
    assert App.added == 0 and counter.value() == 0  # a disabled registry records nothing
    monkeypatch.setenv("VQ360_METRICS_ENABLED", "true")
    install_metrics(App(), version="1", registry=new_registry())
    assert App.added == 1


def test_callback_series_are_capped():
    reg = Registry()
    reg.gauge_callback("vq360_many", "many", lambda: {(str(i),): i for i in range(500)}, ("n",))
    assert reg.render().count("vq360_many{") == 200
