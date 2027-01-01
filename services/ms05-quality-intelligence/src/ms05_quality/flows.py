# ruff: noqa: E501
"""Prefect orchestration of the quality cycle against the existing MS01 workflow."""

from prefect import flow, get_run_logger, task
from prefect.runtime import flow_run

from . import cycle
from .settings import Settings
from .source import Ms01Source, SourceError
from .store import Store


def _context():
    settings = Settings()
    return settings, Store(settings.database)


@task(name="sync-ms01-inspections", retries=2, retry_delay_seconds=2, timeout_seconds=120)
def sync_task(run_id: str):
    settings, store = _context()
    return cycle.sync(settings, store, Ms01Source(settings.auth, settings.inspections, settings.secret_directory))


@task(name="sync-ms01-video-events", retries=1, retry_delay_seconds=2, timeout_seconds=120)
def sync_video_task(run_id: str):
    settings, store = _context()
    return cycle.sync_video(settings, store, Ms01Source(settings.auth, settings.inspections, settings.secret_directory))


@task(name="compute-kpis", timeout_seconds=120)
def kpi_task(run_id: str):
    return cycle.compute_kpis(*_context(), run_id)


@task(name="detect-data-drift", timeout_seconds=300)
def drift_task(run_id: str):
    return cycle.compute_drift(*_context(), run_id)


@task(name="measure-predictive-performance", timeout_seconds=120)
def performance_task(run_id: str):
    return cycle.compute_performance(*_context(), run_id)


@task(name="experimental-predictive-quality", timeout_seconds=300)
def predictive_task(run_id: str):
    return cycle.compute_predictive(*_context(), run_id)


@task(name="evaluate-alerts", timeout_seconds=120)
def alert_task(run_id: str):
    return cycle.evaluate_alerts(*_context(), run_id)


@flow(name="ms05-quality-cycle", retries=0, timeout_seconds=900)
def quality_cycle(run_id: str):
    """Ingest MS01 history, then derive KPIs, drift, predictive agreement and alerts from the same snapshot."""
    log = get_run_logger()
    _, store = _context()
    store.set_flow_run(run_id, flow_run.id)
    summary = {}
    synced = sync_task(run_id, return_state=True)
    if synced.is_completed():
        summary["sync"] = synced.result()
    else:
        summary["sync"] = {"status": "unavailable", "note": "Continuing with cached facts"}
        log.warning("MS01 synchronisation failed; analysing cached facts")
    video = sync_video_task(run_id, return_state=True)
    summary["video_events"] = video.result() if video.is_completed() else {"status": "unavailable", "note": "Video events are not part of the KPIs; continuing"}
    summary["kpi"] = kpi_task(run_id)
    summary["drift"] = drift_task(run_id)
    summary["performance"] = performance_task(run_id)
    predictive = predictive_task(run_id, return_state=True)
    summary["predictive"] = predictive.result() if predictive.is_completed() else {"status": "unavailable", "note": "Experimental module only; continuing"}
    summary["alerts"] = alert_task(run_id)
    summary["automatic_action"] = "none"
    return summary


__all__ = ["SourceError", "quality_cycle"]
