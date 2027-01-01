# ruff: noqa: E501
"""Quality cycle stages shared by the Prefect flow and tests. Nothing here retrains or promotes a model."""

from datetime import UTC, datetime, timedelta

from . import drift, kpi, performance, predictive
from .settings import Settings
from .source import Ms01Source, SourceError
from .store import Conflict, Store


def sync(settings: Settings, store: Store, source: Ms01Source):
    fetched = 0
    try:
        for records, last_time, last_id in source.pages(*store.cursor()):
            store.upsert_records(records, last_time, last_id)
            fetched += len(records)
        store.upsert_records([], *store.cursor())
    except SourceError as exc:
        store.sync_failed(exc.code)
        raise
    return {"fetched": fetched}


VIDEO_ORIGINS = ("simulation", "physical_unverified")


def sync_video(settings: Settings, store: Store, source: Ms01Source):
    """Pull the video-event feed of each origin on its own cursor (resumable, idempotent). A failure of one origin never touches the other."""
    fetched, failed = {}, {}
    for origin in VIDEO_ORIGINS:
        fetched[origin] = 0
        try:
            for events, cursor in source.video_pages(origin, *store.video_cursor(origin)):
                store.upsert_video_events(origin, events, cursor)
                fetched[origin] += len(events)
        except (SourceError, Conflict) as exc:
            code = getattr(exc, "code", "source_unavailable")
            store.video_sync_failed(origin, code)
            failed[origin] = code
    return {"fetched": fetched, "failed": failed}


def compute_kpis(settings: Settings, store: Store, run_id: str):
    stamp = datetime.now(UTC)
    since = (stamp - timedelta(hours=settings.kpi_window_hours)).isoformat()
    scopes = store.scopes()
    for product, source in scopes:
        rows = store.records(product, source, since=since)
        if rows:
            store.add_report(run_id, "kpi", product, source, "ok",
                             kpi.compute(rows, product, stamp.isoformat(), settings.kpi_window_hours))
    return {"scopes": len(scopes)}


def compute_drift(settings: Settings, store: Store, run_id: str):
    done = 0
    for baseline in store.baselines(latest=True):
        product, source = baseline["product"], baseline["source"]
        reference = store.records_by_id(baseline["record_ids"])
        current = store.records(product, source, after=baseline["last_created_at"], newest=settings.drift_window)
        report = drift.analyse(reference, current, minimum=settings.drift_minimum, drift_share=settings.drift_share,
                               threshold=settings.drift_p_value)
        store.add_report(run_id, "drift", product, source, report["status"], {**report, "baseline_id": baseline["id"]})
        done += 1
    return {"baselines": done}


def compute_performance(settings: Settings, store: Store, run_id: str):
    for product, source in store.scopes():
        rows = store.records(product, source, newest=settings.performance_window * 4)
        report = performance.analyse(rows, product, window=settings.performance_window,
                                     minimum=settings.performance_minimum, floor=settings.accuracy_floor)
        store.add_report(run_id, "performance", product, source, report["status"], report)
    return {"scopes": len(store.scopes())}


def compute_predictive(settings: Settings, store: Store, run_id: str):
    """Experimental predictive-quality cycle: rule B2 or abstention, plus Evidently monitoring of the inputs.

    Idempotent per run and scope. It never raises an alert and never touches a model."""
    done = abstained = 0
    for product, source in store.scopes():
        if store.has_report(run_id, "predictive", product, source):
            continue
        rows = store.records(product, source, newest=4000)
        rows.reverse()
        result = predictive.reference(rows, product, source, minimum_inspections=settings.predictive_min_inspections,
                                      minimum_history_days=settings.predictive_min_history_days)
        monitoring = predictive.monitor(rows, minimum_hours=settings.predictive_monitor_minimum,
                                        drift_share=settings.drift_share, threshold=settings.drift_p_value)
        store.add_report(run_id, "predictive", product, source, result["status"],
                         {**result, "monitoring": monitoring, "bundle": predictive.load_bundle()["bundle"]})
        done += 1
        abstained += result["status"] == "abstained"
    return {"scopes": done, "abstained": abstained, "alerts_raised": 0}


def evaluate_alerts(settings: Settings, store: Store, run_id: str):
    """Raise or resolve alerts only for rules that reached a conclusion in this run."""
    opened, resolved = 0, []

    def decide(key, kind, severity, product, source, title, detail, firing):
        nonlocal opened
        if firing:
            opened += store.raise_alert(key, kind, severity, product, source, title, detail) == "opened"
        else:
            resolved.append(key)

    sync_state = store.sync_state()
    decide("source:ms01", "source_unavailable", "critical", "all", "all", "MS01 analytics source is unavailable",
           {"error": sync_state["last_error"], "last_success_at": sync_state["last_success_at"],
            "note": "Reports use cached inspection facts."}, bool(sync_state["last_error"]))
    for report in store.reports_for_run(run_id):
        product, source, payload = report["product"], report["source"], report["payload"]
        scope = f"{product}:{source}"
        if report["kind"] == "kpi":
            late = (payload["pending_review"] >= settings.backlog_limit or (payload["oldest_pending_hours"] or 0)
                    >= settings.backlog_hours)
            decide(f"backlog:{scope}", "review_backlog", "warning", product, source, "Human review backlog",
                   {"pending_review": payload["pending_review"],
                    "oldest_pending_hours": payload["oldest_pending_hours"],
                    "limits": {"count": settings.backlog_limit, "hours": settings.backlog_hours}}, late)
        elif report["kind"] == "drift" and payload["status"] == "ok":
            for family, result in payload["families"].items():
                if result["status"] != "ok":
                    continue
                columns = {name: item["p_value"] for name, item in result["columns"].items() if item["drifted"]}
                severity = "critical" if result["share"] >= 0.8 else "warning"
                decide(f"drift:{family}:{scope}", "data_drift", severity, product, source,
                       f"Statistical drift in {family} features",
                       {"family": family, "share": result["share"], "drifted_p_values": columns,
                        "baseline_id": payload["baseline_id"], "model_changed": payload["model_changed"],
                        "meaning": "Distribution shift only; prediction quality is assessed separately.",
                        "recommended_action": "Investigate the process or acquisition change. No automatic action."},
                       result["dataset_drift"])
        elif report["kind"] == "performance" and payload["status"] == "ok" and not payload["diagnostic_only"]:
            decide(f"degradation:{scope}", "predictive_degradation", "critical", product, source,
                   "Predictive agreement with human reviews degraded",
                   {"reasons": payload["reasons"], "current": payload["current"], "reference": payload["reference"],
                    "p_value": payload["p_value"],
                    "recommended_action": "Review model governance in MS04. No automatic retraining or promotion."},
                   payload["degraded"])
    return {"opened": opened, "resolved": store.resolve_alerts(resolved)}
