"""Choose uncertain inspections while preserving diversity and excluding repeats."""

from math import sqrt

NEAR_DUPLICATE = 0.025
POOL_SIZE = 256


def difference(left, right):
    return sqrt(sum((a - b) ** 2 for a, b in zip(left, right, strict=True)) / len(left)) / 255


def choose(candidates, labelled, limit):
    selected = []
    fingerprints = {row["pixels_sha256"] for row in labelled}
    descriptors = [row["descriptor"] for row in labelled]
    # Keep the closest distance incrementally so selection is bounded by the input pool.
    pool = [(row, min((difference(row["descriptor"], ref) for ref in descriptors), default=1.0))
            for row in candidates if row["pixels_sha256"] not in fingerprints]
    while pool and len(selected) < limit:
        pool = [(row, distance) for row, distance in pool
                if distance >= NEAR_DUPLICATE and row["pixels_sha256"] not in fingerprints]
        if not pool:
            break
        best = min(pool, key=lambda item: (-score(*item), item[0]["id"]))
        row, distance = best
        selected.append({"inspection_id": row["id"], "margin": row["margin"], "novelty": round(distance, 6),
                         "review_required": row["decision"] == "human_review_required"})
        fingerprints.add(row["pixels_sha256"])
        pool = [(item, min(previous, difference(item["descriptor"], row["descriptor"])))
                for item, previous in pool if item["id"] != row["id"]]
    return selected


def score(row, distance):
    return 0.65 / (1 + row["margin"]) + 0.35 * distance
