"""Decode source PNGs and project experimental localization to native pixels."""

import base64
import io

import numpy as np
from PIL import Image, UnidentifiedImageError
from scipy import ndimage

from .domain import VisionError
from .settings import Settings

MAX_REGIONS_RETURNED = 100


def decode_png(data: bytes, settings: Settings) -> Image.Image:
    try:
        with Image.open(io.BytesIO(data), formats=("PNG",)) as image:
            width, height = image.size
            if max(width, height) > settings.max_dimension or width * height > settings.max_pixels:
                raise VisionError("image_dimensions_exceeded", 413)
            if image.mode not in {"RGB", "L"} or getattr(image, "is_animated", False):
                raise VisionError("unsupported_image_mode", 415)
            image.verify()
        with Image.open(io.BytesIO(data), formats=("PNG",)) as image:
            return image.copy()
    except Image.DecompressionBombError:
        raise VisionError("image_dimensions_exceeded", 413) from None
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, OverflowError):
        raise VisionError("invalid_image", 422) from None


def geometry(mask: np.ndarray) -> dict:
    labels, count = ndimage.label(mask, structure=np.ones((3, 3), dtype=bool))
    areas = np.bincount(labels[mask], minlength=count + 1)[1:]
    ordered = np.argsort(-areas, kind="stable")[:MAX_REGIONS_RETURNED] + 1
    regions = []
    if len(ordered):
        mapping = np.full(count + 1, -1, dtype=np.int32)
        indexes = np.arange(len(ordered))
        mapping[ordered] = indexes
        y, x = np.nonzero(mask)
        index = mapping[labels[y, x]]
        take = index >= 0
        index, y, x = index[take], y[take], x[take]
        minima = np.full((2, len(ordered)), max(mask.shape), dtype=np.int64)
        maxima = np.zeros_like(minima)
        sums = np.zeros_like(minima)
        for axis, values in enumerate((x, y)):
            np.minimum.at(minima[axis], index, values)
            np.maximum.at(maxima[axis], index, values)
            np.add.at(sums[axis], index, values)
        for rank, key in enumerate(ordered):
            area = int(areas[key - 1])
            regions.append({"area_px": area, "bbox_xyxy": [*minima[:, rank].tolist(),
                                                            *(maxima[:, rank] + 1).tolist()],
                            "centroid_xy": (sums[:, rank] / area).tolist()})
    return {"affected_fraction": float(areas.sum() / mask.size), "region_count": count,
            "largest_region_area_px": int(areas.max(initial=0)), "regions": regions,
            "regions_truncated": count > MAX_REGIONS_RETURNED}


def png_b64(image: Image.Image) -> str:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def localize(image: Image.Image, spatial: np.ndarray, threshold: float | None, visuals: bool, heatmap_only=False):
    projected = np.asarray(Image.fromarray(spatial).resize(image.size, Image.Resampling.BILINEAR))
    mask = projected > threshold if threshold is not None else None
    pixels = {"heatmap_png_base64": None, "overlay_png_base64": None, "mask_png_base64": None}
    if visuals or heatmap_only:
        low, high = float(projected.min()), float(projected.max())
        normalized = (projected - low) / (high - low) if high > low else np.zeros_like(projected)
        magnitude = np.uint8(np.rint(normalized * 255))
        colour = np.stack((magnitude, magnitude // 3, np.zeros_like(magnitude)), axis=-1)
        heatmap = Image.fromarray(colour)
        pixels["heatmap_png_base64"] = png_b64(heatmap)
        if visuals:
            pixels["overlay_png_base64"] = png_b64(Image.blend(image.convert("RGB"), heatmap, .45))
            if mask is not None:
                pixels["mask_png_base64"] = png_b64(Image.fromarray(mask))
    return pixels, mask, geometry(mask) if mask is not None else None
