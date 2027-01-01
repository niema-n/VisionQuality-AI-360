"""Process metrics read from /proc (Linux containers) with portable fallbacks. Standard library only."""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path

from .registry import Registry

STARTED = time.time()


def _resident_bytes() -> float:
    try:
        pages = int(Path("/proc/self/statm").read_text().split()[1])
        return float(pages * os.sysconf("SC_PAGE_SIZE"))
    except (OSError, ValueError, IndexError, AttributeError):
        try:
            import resource

            return float(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024)
        except (ImportError, OSError):
            return 0.0


def _open_fds() -> float:
    try:
        return float(len(os.listdir("/proc/self/fd")))
    except OSError:
        return 0.0


def register_process_metrics(registry: Registry) -> None:
    if "vq360_process_resident_memory_bytes" in registry.names():
        return
    registry.gauge_callback("vq360_process_resident_memory_bytes", "Resident memory of the process.", _resident_bytes)
    registry.gauge_callback("vq360_process_cpu_seconds_total", "User plus system CPU time of the process.",
                            time.process_time, kind="counter")
    registry.gauge_callback("vq360_process_open_fds", "Open file descriptors.", _open_fds)
    registry.gauge_callback("vq360_process_threads", "Live Python threads.", lambda: float(threading.active_count()))
    registry.gauge_callback("vq360_process_start_time_seconds", "Process start time, Unix epoch.", lambda: STARTED)
