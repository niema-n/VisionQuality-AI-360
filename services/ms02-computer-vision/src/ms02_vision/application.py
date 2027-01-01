"""Orchestrate ephemeral inference, localization and defect reporting."""

from time import perf_counter

from models import rgb_pixels

from .domain import DefectClassifier, ModelSpec
from .imaging import decode_png, localize
from .model_store import ModelStore
from .recognition import colour_descriptor, recognize
from .settings import Settings


def model_info(spec: ModelSpec, available: bool = True):
    return {"product": spec.product, "model": spec.algorithm, "model_version": spec.version,
            "registry_name": spec.registry_name, "registry_version": spec.registry_version,
            "l07_run_id": spec.l07_run_id, "gold_version": spec.gold_version, "image_threshold": spec.image_threshold,
            "pixel_threshold": spec.pixel_threshold, "qualification": spec.qualification, "available": available}


class Vision:
    def __init__(self, settings: Settings, models: ModelStore, classifier: DefectClassifier | None = None) -> None:
        self.settings, self.models, self._classifier = settings, models, classifier

    def catalogue(self):
        return [model_info(spec, available) for spec, available in self.models.catalogue()]

    def recognize(self, data):
        image = decode_png(data, self.settings)
        catalogue = getattr(self.models, "recognition_catalogue", None)
        return recognize(colour_descriptor(image), catalogue() if catalogue is not None else ())

    def analyze(self, category: str, data: bytes, visuals: bool, heatmap_only=False):
        spec = self.models.spec(category)
        started = perf_counter()
        image = decode_png(data, self.settings)
        width, height = image.size
        pixels = rgb_pixels(data, spec.size, image.mode, width, height)
        score, spatial = self.models.infer(spec, pixels)
        inference_ms = (perf_counter() - started) * 1000
        maps = {"heatmap_png_base64": None, "overlay_png_base64": None, "mask_png_base64": None}
        mask = geometry = None
        if spatial is not None:
            maps, mask, geometry = localize(image, spatial, spec.pixel_threshold, visuals, heatmap_only)
        defect_type = self._classifier.classify(image, mask) if self._classifier is not None else "unknown"
        return {**model_info(spec), "raw_score": score, "above_threshold": score > spec.image_threshold,
                "decision": spec.decide(score), "inference_ms": inference_ms,
                "analysis_ms": (perf_counter() - started) * 1000, "width": width, "height": height,
                "image_mode": image.mode, "localization": "available" if spatial is not None else "unavailable",
                "segmentation": "experimental" if mask is not None else "not_qualified", **maps,
                "geometry": geometry, "business_severity": "undetermined", "defect_type": defect_type}
