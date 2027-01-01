# ruff: noqa: E501
"""Prometheus state gauges of MS05, computed at scrape time from the persistent store.

The cycle runs in the Prefect worker (another process), so no counter could be shared with the API process: the
store (SQLite, shared volume) is the single source of truth and every gauge below is derived from it, with a short
cache so that several scrapes do not hammer the database. Real operation and qualification are never merged
(``data_origin``), and nothing here raises an alert or triggers an action.
"""

import threading
import time
from datetime import UTC, datetime

from .performance import summarise

ORIGIN = {"operational": "production", "qualification": "qualification"}
VIDEO_ORIGINS = {"simulation", "physical_unverified"}
FAMILIES = {"visual", "score", "decision", "other"}
CACHE_SECONDS = 10.0


def epoch(value):
    """Unix time of an ISO-8601 stamp written by the store (UTC when it carries no offset); 0.0 if unreadable."""
    try:
        stamp = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return 0.0
    return (stamp if stamp.tzinfo else stamp.replace(tzinfo=UTC)).timestamp()


class QualityTelemetry:
    def __init__(self, registry, store, settings) -> None:
        self.store, self.settings = store, settings
        self._lock = threading.Lock()
        self._cached: tuple[float, dict] | None = None
        gauge = registry.gauge_callback
        gauge("vq360_quality_alerts_open", "Open or acknowledged MS05 alerts by kind and severity.",
              lambda: self.snapshot()["alerts"], ("kind", "severity"))
        gauge("vq360_quality_runs_recorded", "Analysis cycles recorded by status.",
              lambda: self.snapshot()["runs"], ("status",))
        gauge("vq360_quality_last_successful_run_timestamp_seconds", "Unix time of the last successful cycle (0 if none).",
              lambda: self.snapshot()["last_run"])
        gauge("vq360_quality_source_up", "1 when the last synchronisation with MS01 succeeded.",
              lambda: self.snapshot()["source_up"])
        gauge("vq360_quality_source_last_success_timestamp_seconds", "Unix time of the last MS01 synchronisation (0 if none).",
              lambda: self.snapshot()["source_last"])
        gauge("vq360_quality_records", "Inspection facts held by MS05 by product and data origin.",
              lambda: self.snapshot()["records"], ("product", "data_origin"))
        gauge("vq360_quality_drift_detected", "1 when the latest drift report finds dataset drift.",
              lambda: self.snapshot()["drift"], ("product", "data_origin", "family"))
        gauge("vq360_quality_drift_share", "Share of drifted columns in the latest drift report.",
              lambda: self.snapshot()["share"], ("product", "data_origin", "family"))
        gauge("vq360_quality_label_coverage_ratio", "Share of inspection facts carrying a definitive human label (0-1).",
              lambda: self.snapshot()["coverage"], ("product", "data_origin"))
        gauge("vq360_quality_labelled_records", "Facts by labelling state (reviewed, pending, unresolved); abstained counts every fact the model referred to a human, labelled or not.",
              lambda: self.snapshot()["labels"], ("product", "data_origin", "state"))
        gauge("vq360_quality_confusion_records", "Confusion cells of the model against human labels; abstentions are separate cells.",
              lambda: self.snapshot()["confusion"], ("product", "data_origin", "cell"))
        gauge("vq360_quality_performance_ratio", "Precision, recall, F1, false-positive rate and accuracy on decided, labelled cases.",
              lambda: self.snapshot()["ratios"], ("product", "data_origin", "metric"))
        gauge("vq360_quality_video_events_recorded", "Video events held by MS05 by origin (never merged).",
              lambda: self.snapshot()["video"], ("data_origin",))
        gauge("vq360_quality_predictive_reports_recorded", "Experimental predictive reports by status.",
              lambda: self.snapshot()["predictive"], ("status",))

    def snapshot(self) -> dict:
        with self._lock:
            if self._cached and time.monotonic() - self._cached[0] < CACHE_SECONDS:
                return self._cached[1]
            data = self._read()
            self._cached = (time.monotonic(), data)
            return data

    def _read(self) -> dict:
        store = self.store
        with store.connect() as db:
            alerts = {(r["kind"], r["severity"]): r["n"] for r in db.execute(
                "SELECT kind,severity,COUNT(*) AS n FROM alerts WHERE status IN ('open','acknowledged') GROUP BY kind,severity")}
            runs = {(r["status"],): r["n"] for r in db.execute("SELECT status,COUNT(*) AS n FROM runs GROUP BY status")}
            last = db.execute("SELECT MAX(finished_at) FROM runs WHERE status='succeeded'").fetchone()[0]
            records = {}
            for r in db.execute("SELECT product,source,COUNT(*) AS n FROM records GROUP BY product,source"):
                records[(r["product"], ORIGIN.get(r["source"], "other"))] = r["n"]
            groups: dict[tuple, list] = {}
            for r in db.execute("SELECT product,source,verdict,decision,above_threshold,COUNT(*) AS n FROM records GROUP BY 1,2,3,4,5"):
                groups.setdefault((r["product"], ORIGIN.get(r["source"], "other")), []).append((r["verdict"], r["decision"], r["above_threshold"], r["n"]))
            predictive = {(r["status"],): r["n"] for r in db.execute(
                "SELECT status,COUNT(*) AS n FROM reports WHERE kind='predictive' GROUP BY status")}
        state = store.sync_state()
        drift, share = {}, {}
        for baseline in store.baselines(latest=True):
            product, origin = baseline["product"], ORIGIN.get(baseline["source"], "other")
            for report in store.reports("drift", product, baseline["source"], 1):
                for family, result in report["payload"].get("families", {}).items():
                    if result.get("status") == "ok":
                        key = (product, origin, family if family in FAMILIES else "other")
                        drift[key], share[key] = float(bool(result.get("dataset_drift"))), float(result.get("share", 0.0))
        coverage, labels, confusion, ratios = {}, {}, {}, {}
        for (product, origin), rows in groups.items():
            summary = summarise(rows)
            if summary["label_coverage"] is not None:
                coverage[(product, origin)] = summary["label_coverage"]
            for label in ("reviewed", "pending", "unresolved"):
                labels[(product, origin, label)] = summary[label]
            labels[(product, origin, "abstained")] = summary["abstentions"]
            for name, value in summary["confusion"].items():
                confusion[(product, origin, name)] = value
            for name, value in summary["ratios"].items():
                if value is not None:
                    ratios[(product, origin, name)] = value
        video = {(o,): v["events"] for o, v in store.video_summary().items() if o in VIDEO_ORIGINS}
        return {"alerts": alerts, "runs": runs, "last_run": epoch(last) if last else 0.0,
                "source_up": 0.0 if state["last_error"] else 1.0,
                "source_last": epoch(state["last_success_at"]) if state["last_success_at"] else 0.0,
                "records": records, "coverage": coverage, "labels": labels, "confusion": confusion, "ratios": ratios, "drift": drift, "share": share, "video": video, "predictive": predictive}
