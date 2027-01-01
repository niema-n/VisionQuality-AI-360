"""Bound source images and derive fingerprints for selection."""

import hashlib
import io
import warnings
from dataclasses import dataclass

from PIL import Image, ImageStat

from .domain import WorkflowError

MAX_IMAGE_BYTES = 8 * 1024 * 1024


@dataclass(frozen=True)
class ImageInfo:
    sha256: str
    pixels_sha256: str
    width: int
    height: int
    descriptor: bytes


def inspect_image(data: bytes) -> ImageInfo:
    if not data or len(data) > MAX_IMAGE_BYTES:
        raise WorkflowError("invalid_image_size", 413)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data), formats=("PNG",)) as png:
                width, height = png.size
                if max(width, height) > 4096 or width * height > 4_194_304:
                    raise WorkflowError("invalid_image_dimensions", 413)
                if png.mode not in {"RGB", "L"} or getattr(png, "n_frames", 1) != 1:
                    raise WorkflowError("unsupported_image_mode", 415)
                png.verify()
        with Image.open(io.BytesIO(data), formats=("PNG",)) as png:
            rgb = png.convert("RGB")
            digest = hashlib.sha256(f"{width}x{height}\0".encode() + rgb.tobytes()).hexdigest()
            thumbnail = rgb.resize((8, 8), Image.Resampling.BILINEAR)
            descriptor = thumbnail.convert("L").tobytes() + bytes(round(x) for x in ImageStat.Stat(thumbnail).mean)
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise WorkflowError("invalid_image_dimensions", 413) from None
    except (OSError, SyntaxError, ValueError):
        raise WorkflowError("invalid_png", 422) from None
    return ImageInfo(hashlib.sha256(data).hexdigest(), digest, width, height, descriptor)
