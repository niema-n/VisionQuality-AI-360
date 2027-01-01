"""Prometheus domain metrics of MS01 (inspections, reviews, workflow refusals). No identity, image or token."""

ORIGIN = {"operational": "production", "qualification": "qualification"}
DECISIONS = {"experimental_anomaly", "experimental_no_anomaly", "human_review_required"}
VERDICTS = {"normal", "defect", "unresolved"}
DATA_ORIGINS = {"production", "qualification"}


class InspectionTelemetry:
    def __init__(self, registry) -> None:
        self.inspections = registry.counter(
            "vq360_inspections_total", "Inspections stored by product, data origin and model decision.",
            ("product", "data_origin", "decision"), allowed={"data_origin": DATA_ORIGINS, "decision": DECISIONS})
        self.replays = registry.counter("vq360_inspections_replayed_total", "Idempotent replays (nothing stored).",
                                        ("product",))
        self.reviews = registry.counter("vq360_reviews_total", "Human reviews recorded by verdict.", ("verdict",),
                                        allowed={"verdict": VERDICTS})
        self.errors = registry.counter("vq360_workflow_errors_total", "Refusals and failures by stable error code.",
                                       ("code",), max_series=60)

    def inspection(self, item, created: bool) -> None:
        """``item`` is the stored inspection (a mapping, or a model with the same fields)."""
        get = item.get if isinstance(item, dict) else lambda key, default=None: getattr(item, key, default)
        product = get("product", "other")
        if not created:
            self.replays.inc(product=product)
            return
        result = get("result") or {}
        decision = result.get("decision", "other") if isinstance(result, dict) else "other"
        self.inspections.inc(product=product, data_origin=ORIGIN.get(get("source"), "other"), decision=decision)

    def review(self, verdict: str) -> None:
        self.reviews.inc(verdict=verdict)
