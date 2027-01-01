"""VisionQuality AI 360 shared observability library (Prometheus metrics, bounded cardinality, no dependency)."""

from .http import CONTENT_TYPE, install_metrics, new_registry
from .registry import FORBIDDEN_LABELS, Counter, Gauge, Histogram, Registry

DATA_ORIGINS = ("production", "simulation", "qualification")
"""Every domain metric about inspected parts carries ``data_origin``: real operation, simulated flow, qualification."""

__all__ = [
    "CONTENT_TYPE", "DATA_ORIGINS", "FORBIDDEN_LABELS", "Counter", "Gauge", "Histogram", "Registry",
    "install_metrics", "new_registry",
]
