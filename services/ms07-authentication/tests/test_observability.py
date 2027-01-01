"""L16.1 - MS07 security telemetry: audit events become labelled counters, never identifiers; refusals are coded."""

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import create_engine, insert
from vq360_observability import new_registry

from ms07_authentication.infrastructure.database import audit_events, metadata
from ms07_authentication.telemetry import AuthTelemetry


def engine_with(events):
    engine = create_engine("sqlite://")
    metadata.create_all(engine, tables=[audit_events])
    with engine.begin() as connection:
        for index, name in enumerate(events, 1):
            connection.execute(insert(audit_events).values(
                id=index, at=datetime.now(UTC), event=name, actor_id=uuid4(), target_id=uuid4(), session_id=uuid4()))
    return engine


def test_audit_events_are_counted_by_type_without_any_identifier():
    registry = new_registry()
    AuthTelemetry(registry, engine_with(["login_failed"] * 3 + ["login_succeeded", "refresh_reuse_detected", "weird"]))
    text = registry.render()
    assert 'vq360_auth_audit_events_total{event="login_failed"} 3' in text
    assert 'vq360_auth_audit_events_total{event="refresh_reuse_detected"} 1' in text
    assert 'vq360_auth_audit_events_total{event="other"} 1' in text  # an unknown event type never becomes a new label
    assert "# TYPE vq360_auth_audit_events_total counter" in text
    assert "actor" not in text and "target" not in text and "session" not in text


def test_refusal_codes_are_bounded():
    registry = new_registry()
    telemetry = AuthTelemetry(registry, engine_with([]))
    telemetry.errors.inc(code="rate_limited")
    telemetry.errors.inc(code="<script>")
    text = registry.render()
    assert 'vq360_auth_errors_total{code="rate_limited"} 1' in text
    assert 'vq360_auth_errors_total{code="other"} 1' in text


def test_a_database_outage_never_breaks_the_scrape():
    registry = new_registry()
    engine = create_engine("sqlite://")  # no audit table: the query fails
    AuthTelemetry(registry, engine)
    text = registry.render()
    assert 'vq360_metrics_collect_errors_total{metric="vq360_auth_audit_events_total"} 1' in text
