"""Prometheus domain metrics of MS06: turns by outcome, model latency, refusals. No conversation, user or prompt."""

STATUSES = {"evidence", "observation", "abstention"}
TURN_SECONDS = (0.5, 1.0, 2.5, 5.0, 10.0, 20.0, 40.0, 80.0, 160.0)


class AssistantTelemetry:
    def __init__(self, registry, in_progress) -> None:
        self.turns = registry.counter("vq360_assistant_turns_total", "Assistant turns by outcome.", ("status",),
                                      allowed={"status": STATUSES})
        self.duration = registry.histogram("vq360_assistant_turn_seconds", "Assistant turn duration (model included).",
                                           buckets=TURN_SECONDS)
        self.facts = registry.counter("vq360_assistant_facts_total", "Verified business facts returned.")
        self.limitations = registry.counter("vq360_assistant_limitations_total",
                                            "Limitations reported with an answer, by stable code.", ("code",),
                                            max_series=60)
        self.errors = registry.counter("vq360_assistant_errors_total", "Refusals and failures by stable error code.",
                                       ("code",), max_series=40)
        registry.gauge_callback("vq360_assistant_turns_in_progress", "Turns being answered.",
                                lambda: float(in_progress()))

    def answered(self, answer, seconds: float) -> None:
        self.turns.inc(status=answer.status)
        self.duration.observe(seconds)
        self.facts.inc(float(len(answer.facts)))
        for code in answer.limitations:
            self.limitations.inc(code=code)
