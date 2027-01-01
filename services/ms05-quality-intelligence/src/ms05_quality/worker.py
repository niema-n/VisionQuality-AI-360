"""Run queued and scheduled quality cycles through Prefect."""

import logging
import time
from datetime import UTC, datetime, timedelta

from .settings import Settings
from .store import Conflict, Store

log = logging.getLogger("ms05.worker")


def schedule_due(settings: Settings, store: Store):
    if settings.schedule_seconds <= 0:
        return
    last = store.last_scheduled()
    if last is None or datetime.fromisoformat(last) + timedelta(seconds=settings.schedule_seconds) <= datetime.now(UTC):
        try:
            store.enqueue_run("scheduled", None)
        except Conflict:
            pass


def execute(store: Store, run_id: str):
    from .flows import quality_cycle

    try:
        summary = quality_cycle(run_id)
        store.finish_run(run_id, "succeeded", summary)
    except Exception as exc:  # Prefect, network and database failures all end the run without stopping the worker
        log.exception("quality cycle failed")
        store.finish_run(run_id, "failed", error=type(exc).__name__)


def main():
    logging.basicConfig(level=logging.INFO)
    settings = Settings()
    store = Store(settings.database)
    while True:
        try:
            schedule_due(settings, store)
            run_id = store.claim_run()
            if run_id:
                execute(store, run_id)
            else:
                time.sleep(2)
        except Exception:
            log.exception("worker iteration failed")
            time.sleep(5)


if __name__ == "__main__":
    main()
