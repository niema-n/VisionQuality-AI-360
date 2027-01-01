# ruff: noqa: E501
"""Route detector boxes to specialised anomaly models - and ABSTAIN whenever that would claim more than is qualified.

Policy (versioned, explicit): a detector class is only a hint about the *kind* of object. It never proves that the object is
the specific part an anomaly model was trained on, and an anomaly model that is not a qualified candidate must not speak.
Nothing here ever declares a part conforming: the strongest positive outcome is `no_anomaly_signal_experimental`, which is a
signal of one experimental model on one crop, not a conformity decision. `conformity_claimed` is always False.
"""

from __future__ import annotations

import io
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from PIL import Image

POLICY_VERSION = "l15c3-1"
ALLOWED_QUALIFICATIONS = frozenset({"experimental_candidate"})  # predictive_no_go and anything unknown never analyse
DEFAULT_POLICY: dict[str, Any] = {
    "version": POLICY_VERSION,
    "min_detection_confidence": 0.5,
    "min_crop_px": 64,
    "crop_margin": 0.10,
    "max_objects": 8,
    # The anomaly models were trained on whole, centred frames. Cropping to a box shifts the scale and the model then raises
    # false alarms on known-good parts (framing_probe: 5/8 and 8/8 alerts at 90 % / 70 % crops versus 0/8 full frame), so the
    # default is to analyse the WHOLE frame, and only when exactly one confident object is in it and it fills enough of it.
    "framing": {"mode": "full_frame", "single_object_only": True, "min_box_area_fraction": 0.10},
    "classes": {
        # The MVTec metal_nut model covers ONE lobed metal nut, not nuts in general: the operator must declare the product.
        "Nut": {"product": "metal_nut", "requires_declared_product": True},
        # The Screw model is `predictive_no_go` (L08: recall 0.555): it abstains through its qualification, whatever is declared.
        "Screw": {"product": "screw", "requires_declared_product": True},
        "Bolt": {"product": None, "reason": "no_anomaly_model"},
        "Washer": {"product": None, "reason": "no_anomaly_model"},
    },
}


@dataclass(frozen=True)
class Route:
    action: str  # "analyze" | "abstain"
    product: str | None
    reason: str


def decide(label: str, confidence: float, box: tuple[float, float, float, float], *, declared_product: str | None,
           catalogue: dict[str, dict], policy: dict[str, Any] = DEFAULT_POLICY) -> Route:
    """Pure routing decision for one detection. Order matters: the first failing guard wins and is reported."""
    rule = policy["classes"].get(label)
    if rule is None:
        return Route("abstain", None, "unknown_detector_class")
    if confidence < policy["min_detection_confidence"]:
        return Route("abstain", rule.get("product"), "low_detection_confidence")
    if min(box[2] - box[0], box[3] - box[1]) < policy["min_crop_px"]:
        return Route("abstain", rule.get("product"), "crop_too_small")
    product = rule.get("product")
    if product is None:
        return Route("abstain", None, rule.get("reason", "no_anomaly_model"))
    if rule.get("requires_declared_product"):
        if declared_product is None:
            return Route("abstain", product, "part_identity_unconfirmed")
        if declared_product != product:
            return Route("abstain", product, "declared_product_mismatch")
    entry = catalogue.get(product)
    if entry is None or not entry.get("available"):
        return Route("abstain", product, "model_unavailable")
    if entry.get("qualification") not in ALLOWED_QUALIFICATIONS:
        return Route("abstain", product, "model_not_qualified")
    return Route("analyze", product, "eligible")


def crop_png(image: Image.Image, box: tuple[float, float, float, float], margin: float) -> bytes:
    width, height = image.size
    pad_x, pad_y = (box[2] - box[0]) * margin, (box[3] - box[1]) * margin
    left, top = max(0, round(box[0] - pad_x)), max(0, round(box[1] - pad_y))
    right, bottom = min(width, round(box[2] + pad_x)), min(height, round(box[3] + pad_y))
    out = io.BytesIO()
    image.crop((left, top, right, bottom)).save(out, "PNG")
    return out.getvalue()


def frame_png(image: Image.Image, box: tuple[float, float, float, float], policy: dict[str, Any]) -> bytes:
    """The picture handed to the anomaly model: the whole frame (default) or, only for a model qualified on crops, the crop."""
    if policy["framing"]["mode"] == "crop":
        return crop_png(image, box, policy["crop_margin"])
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


def framing_problem(image: Image.Image, box: tuple[float, float, float, float], detections: list[dict], policy: dict[str, Any]) -> str | None:
    framing = policy["framing"]
    if framing["mode"] == "crop":
        return None
    confident = [d for d in detections if d["confidence"] >= policy["min_detection_confidence"]]
    if framing["single_object_only"] and len(confident) > 1:
        return "framing_mismatch_multiple_objects"
    if (box[2] - box[0]) * (box[3] - box[1]) < framing["min_box_area_fraction"] * image.width * image.height:
        return "framing_mismatch_object_too_small"
    return None


def interpret(analysis: dict) -> str:
    """Map an anomaly-model answer to a routed outcome. There is deliberately no 'conforming' outcome."""
    decision = analysis.get("decision")
    if decision == "human_review_required":
        return "human_review_required"
    if decision == "experimental_anomaly":
        return "anomaly_suspected"
    if decision == "experimental_no_anomaly":
        return "no_anomaly_signal_experimental"
    return "human_review_required"


def route_image(image: Image.Image, detections: list[dict], *, declared_product: str | None, catalogue: dict[str, dict],
                analyze: Callable[[str, bytes], dict], policy: dict[str, Any] = DEFAULT_POLICY) -> dict:
    """Route every detection; `analyze(product, crop_png)` is only called for eligible ones."""
    items: list[dict] = []
    ordered = sorted(detections, key=lambda d: -d["confidence"])
    for index, det in enumerate(ordered):
        box = tuple(det["bbox_xyxy"])
        item = {"label": det["label"], "confidence": det["confidence"], "bbox_xyxy": box}
        if index >= policy["max_objects"]:
            item |= {"action": "abstain", "product": None, "reason": "too_many_objects", "outcome": "abstained"}
        else:
            route = decide(det["label"], det["confidence"], box, declared_product=declared_product, catalogue=catalogue, policy=policy)
            item |= {"action": route.action, "product": route.product, "reason": route.reason}
            if route.action == "analyze":
                framing = framing_problem(image, box, ordered, policy)
                if framing:
                    item |= {"action": "abstain", "reason": framing, "outcome": "abstained"}
                    items.append(item)
                    continue
                try:
                    analysis = analyze(route.product, frame_png(image, box, policy))
                except Exception as error:  # noqa: BLE001 - a failing model must abstain, never propagate a guess
                    item |= {"action": "abstain", "reason": "analysis_failed", "outcome": "abstained", "error": type(error).__name__}
                else:
                    item |= {"outcome": interpret(analysis), "model_decision": analysis.get("decision"), "raw_score": analysis.get("raw_score"),
                             "image_threshold": analysis.get("image_threshold"), "qualification": analysis.get("qualification"),
                             "model_version": analysis.get("model_version"), "registry_version": analysis.get("registry_version")}
            else:
                item["outcome"] = "abstained"
        items.append(item)
    outcomes = {i["outcome"] for i in items}
    return {"policy_version": policy["version"], "declared_product": declared_product, "conformity_claimed": False,
            "scope": "experimental_signal_only", "objects": len(items), "analysed": sum(1 for i in items if i["action"] == "analyze" and i["outcome"] != "abstained"),
            "abstained": sum(1 for i in items if i["outcome"] == "abstained"), "outcomes": sorted(outcomes), "items": items}
