"""One-day-ahead experimental forecasts from chronological reviewed outcomes."""

from collections import defaultdict
from datetime import UTC, datetime, timedelta
from statistics import mean


def observations(rows):
    days = defaultdict(list)
    for row in rows:
        if row["verdict"] in {"normal", "defect"} and row["reviewed_at"]:
            timestamp = datetime.fromisoformat(row["reviewed_at"]).astimezone(UTC)
            days[timestamp.date().isoformat()].append(int(row["verdict"] == "defect"))
    return [(day, mean(values)) for day, values in sorted(days.items()) if len(values) >= 3]


def moving_average(past):
    return mean(value for _, value in past[-3:])


def evaluate(rows, source, *, simulate=False):
    if simulate:
        start = datetime(2025, 1, 1, tzinfo=UTC)
        points = [((start + timedelta(days=i)).date().isoformat(), (2 + (i // 4) + i % 2) / 20) for i in range(16)]
    else:
        points = observations(rows)
    result = {"source": "simulation" if simulate or source == "qualification" else "operational",
              "observed_days": len(points), "metric": "reviewed_defect_rate",
              "experimental": True}
    if len(points) < 8:
        return {**result, "status": "insufficient_data"}
    split = max(5, int(len(points) * .75))
    errors, baseline = [], []
    for index in range(split, len(points)):
        past, actual = points[:index], points[index][1]
        errors.append(abs(moving_average(past) - actual))
        baseline.append(abs(past[-1][1] - actual))
    return {**result, "status": "evaluated", "validation": "rolling_origin",
            "training_through": points[split - 1][0], "validation_from": points[split][0],
            "validation_through": points[-1][0], "validation_count": len(errors),
            "mae": mean(errors), "persistence_mae": mean(baseline), "prediction": moving_average(points),
            "horizon": "next_observed_day"}
