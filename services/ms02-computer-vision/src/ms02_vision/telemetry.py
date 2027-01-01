"""Prometheus domain metrics of MS02 (analyses, errors, detections, video sessions). No identity, image or token."""

from .domain import Decision

DECISIONS = {decision.value for decision in Decision}
DETECTION_LABELS = {"Bolt", "Nut", "Screw", "Washer"}
VIDEO_ORIGINS = {"simulation", "physical_unverified"}
SECONDS = (0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0)


class VisionTelemetry:
    def __init__(self, registry) -> None:
        self.analyses = registry.counter("vq360_vision_analyses_total", "Anomaly analyses by product and decision.",
                                         ("product", "decision"), allowed={"decision": DECISIONS})
        self.inference = registry.histogram("vq360_vision_inference_seconds", "Model inference time by product.",
                                            ("product",), buckets=SECONDS)
        self.errors = registry.counter("vq360_vision_errors_total", "Refusals and failures by stable error code.",
                                       ("code",), max_series=60)
        self.detections = registry.counter("vq360_vision_detections_total", "Detected boxes by class.", ("label",),
                                           allowed={"label": DETECTION_LABELS})
        self.sessions = registry.counter("vq360_video_sessions_total", "Closed video sessions.",
                                         ("data_origin", "end_reason"), allowed={"data_origin": VIDEO_ORIGINS},
                                         max_series=40)
        self.frames = registry.counter("vq360_video_frames_processed_total", "Frames analysed in video sessions.",
                                       ("data_origin",), allowed={"data_origin": VIDEO_ORIGINS})
        self.dropped = registry.counter("vq360_video_frames_dropped_total", "Frames shed (rate limit, overload).",
                                        ("data_origin",), allowed={"data_origin": VIDEO_ORIGINS})
        self.tracks = registry.counter("vq360_video_tracks_confirmed_total", "Confirmed tracks.", ("data_origin",),
                                       allowed={"data_origin": VIDEO_ORIGINS})
        self.abstentions = registry.counter("vq360_video_abstentions_total", "Tracks left unqualified, by reason.",
                                            ("data_origin", "reason"), allowed={"data_origin": VIDEO_ORIGINS},
                                            max_series=60)

    def analysis(self, product: str, result) -> None:
        raw = result.get("decision") if isinstance(result, dict) else getattr(result, "decision", None)
        decision = str(raw or "")
        self.analyses.inc(product=product, decision=decision)
        millis = getattr(result, "inference_ms", None)
        if millis is None and isinstance(result, dict):
            millis = result.get("inference_ms")
        if millis is not None:
            self.inference.observe(float(millis) / 1000.0, product=product)

    def detection(self, boxes) -> None:
        for box in boxes:
            self.detections.inc(label=box["label"])

    def video_closed(self, record: dict) -> None:
        origin = record.get("origin", "other")
        self.sessions.inc(data_origin=origin, end_reason=record.get("end_reason", "other"))
        self.frames.inc(float(record.get("frames_processed", 0)), data_origin=origin)
        self.dropped.inc(float(record.get("frames_dropped", 0)), data_origin=origin)
        self.tracks.inc(float(len(record.get("tracks", ()))), data_origin=origin)
        for reason, count in (record.get("abstentions") or {}).items():
            self.abstentions.inc(float(count), data_origin=origin, reason=reason)


CURRENT: VisionTelemetry | None = None  # one application per process: the video module reports through it
