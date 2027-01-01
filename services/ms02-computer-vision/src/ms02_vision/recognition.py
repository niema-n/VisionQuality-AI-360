"""Experimental colour-prototype recognition with explicit abstention."""

import math

from PIL import ImageStat


def colour_descriptor(image):
    return [value / 255 for value in ImageStat.Stat(image.convert("RGB")).mean]


def recognize(descriptor, catalogue):
    ranked = []
    for row in catalogue:
        prototype = row.get("recognition")
        if prototype is not None:
            ranked.append((math.dist(descriptor, prototype["centroid"]), row["code"], prototype["radius"]))
    ranked.sort()
    if ranked:
        distance, product, radius = ranked[0]
        ambiguous = len(ranked) > 1 and ranked[1][0] - distance < .06
        if distance <= radius and not ambiguous:
            return {"product": product, "decision": "recognized", "distance": distance, "experimental": True}
    return {"product": None, "decision": "unknown", "distance": None, "experimental": True}
