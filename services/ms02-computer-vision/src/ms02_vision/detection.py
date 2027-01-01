# ruff: noqa: E501
"""Isolated object detector (exploratory YOLO26n, OpenVINO runtime) - NOT part of the anomaly pipeline.

This module never touches the PatchCore/PaDiM models, thresholds or decisions. It decodes the raw head of an
Ultralytics-exported OpenVINO graph ([1, 4 + classes, anchors]) with plain NumPy, so the service needs only the
Apache-2.0 `openvino` runtime and not the AGPL-3.0 `ultralytics` package. The detector is exploratory: it is not
promoted, not qualified, and every response says so.
"""

from __future__ import annotations

import hashlib
import threading
from dataclasses import dataclass
from pathlib import Path

import numpy as np

STATUS = "exploratory_not_promoted"
PAD_VALUE = 114


@dataclass(frozen=True)
class Detection:
    label: str
    confidence: float
    bbox_xyxy: tuple[float, float, float, float]  # pixels of the ORIGINAL image


def bilinear_resize(image: np.ndarray, width: int, height: int) -> np.ndarray:
    """Plain bilinear sampling at pixel centres (what OpenCV INTER_LINEAR does; PIL's resize adds an anti-alias filter
    that changes detections slightly, so it is deliberately not used)."""
    src_h, src_w = image.shape[:2]
    ys = np.clip((np.arange(height) + 0.5) * src_h / height - 0.5, 0, src_h - 1)
    xs = np.clip((np.arange(width) + 0.5) * src_w / width - 0.5, 0, src_w - 1)
    y0, x0 = np.floor(ys).astype(int), np.floor(xs).astype(int)
    y1, x1 = np.minimum(y0 + 1, src_h - 1), np.minimum(x0 + 1, src_w - 1)
    wy, wx = (ys - y0)[:, None, None], (xs - x0)[None, :, None]
    img = image.astype(np.float32)
    top = img[y0][:, x0] * (1 - wx) + img[y0][:, x1] * wx
    bottom = img[y1][:, x0] * (1 - wx) + img[y1][:, x1] * wx
    return np.rint(top * (1 - wy) + bottom * wy).astype(np.uint8)


def letterbox(image: np.ndarray, size: int) -> tuple[np.ndarray, float, tuple[int, int]]:
    """Resize keeping the aspect ratio and pad to size x size (centred), like Ultralytics. image: HxWx3 uint8 RGB."""
    height, width = image.shape[:2]
    ratio = min(size / height, size / width)
    new_w, new_h = round(width * ratio), round(height * ratio)
    resized = bilinear_resize(image, new_w, new_h)
    canvas = np.full((size, size, 3), PAD_VALUE, dtype=np.uint8)
    left, top = (size - new_w) // 2, (size - new_h) // 2
    canvas[top : top + new_h, left : left + new_w] = resized
    return canvas, ratio, (left, top)


def iou_one_to_many(box: np.ndarray, boxes: np.ndarray) -> np.ndarray:
    x1, y1 = np.maximum(box[0], boxes[:, 0]), np.maximum(box[1], boxes[:, 1])
    x2, y2 = np.minimum(box[2], boxes[:, 2]), np.minimum(box[3], boxes[:, 3])
    inter = np.clip(x2 - x1, 0, None) * np.clip(y2 - y1, 0, None)
    union = (box[2] - box[0]) * (box[3] - box[1]) + (boxes[:, 2] - boxes[:, 0]) * (boxes[:, 3] - boxes[:, 1]) - inter
    return inter / np.maximum(union, 1e-9)


def decode(raw: np.ndarray, names: list[str], ratio: float, pad: tuple[int, int], shape: tuple[int, int],
           conf: float = 0.25, iou: float = 0.5, max_det: int = 100, agnostic: bool = True) -> list[Detection]:
    """raw: [1, 4 + n_classes, anchors] (xywh in letterboxed pixels, class scores already in 0..1)."""
    pred = raw[0].T  # anchors x (4 + classes)
    scores = pred[:, 4:]
    cls = scores.argmax(1)
    score = scores[np.arange(len(scores)), cls]
    keep = score >= conf
    pred, cls, score = pred[keep], cls[keep], score[keep]
    if not len(score):
        return []
    xywh = pred[:, :4]
    xyxy = np.stack([xywh[:, 0] - xywh[:, 2] / 2, xywh[:, 1] - xywh[:, 3] / 2, xywh[:, 0] + xywh[:, 2] / 2, xywh[:, 1] + xywh[:, 3] / 2], 1)
    xyxy[:, [0, 2]] = (xyxy[:, [0, 2]] - pad[0]) / ratio
    xyxy[:, [1, 3]] = (xyxy[:, [1, 3]] - pad[1]) / ratio
    xyxy[:, [0, 2]] = xyxy[:, [0, 2]].clip(0, shape[1])
    xyxy[:, [1, 3]] = xyxy[:, [1, 3]].clip(0, shape[0])
    kept: list[int] = []
    for c in ([None] if agnostic else np.unique(cls)):  # one physical part = one label by default
        idx = np.arange(len(cls)) if c is None else np.where(cls == c)[0]
        idx = idx[np.argsort(-score[idx])]
        while len(idx) and len(kept) < 10 * max_det:
            kept.append(int(idx[0]))
            if len(idx) == 1:
                break
            idx = idx[1:][iou_one_to_many(xyxy[idx[0]], xyxy[idx[1:]]) < iou]
    kept.sort(key=lambda i: -score[i])
    return [Detection(names[int(cls[i])], float(score[i]), tuple(float(v) for v in xyxy[i])) for i in kept[:max_det]]


class OpenVinoDetector:
    """Loads `<dir>/best.xml` (+ `metadata.yaml` for class names and size). Calls are serialised by a lock (one infer request)."""

    def __init__(self, model_dir: Path, threads: int = 2, expected_sha256: str | None = None) -> None:
        import openvino as ov  # noqa: PLC0415

        xml = Path(model_dir) / "best.xml"
        meta = Path(model_dir) / "metadata.yaml"
        if not xml.is_file() or not meta.is_file():
            raise FileNotFoundError(f"detector files missing in {model_dir}")
        self.names, self.size = self._read_meta(meta)
        self.sha256 = hashlib.sha256((Path(model_dir) / "best.bin").read_bytes()).hexdigest()
        if expected_sha256 and self.sha256 != expected_sha256:  # fail closed before anything is compiled or served
            raise ValueError("detector weights do not match the expected SHA-256: refusing to serve them")
        self._lock = threading.Lock()  # a compiled model owns ONE infer request: concurrent calls raise 'Infer Request is busy'
        core = ov.Core()
        self._compiled = core.compile_model(core.read_model(str(xml)), "CPU", {"INFERENCE_NUM_THREADS": str(threads)})

    @staticmethod
    def _read_meta(path: Path) -> tuple[list[str], int]:
        import yaml  # noqa: PLC0415

        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        names = [data["names"][k] for k in sorted(data["names"])]
        return names, int(data["imgsz"][0])

    def detect(self, rgb: np.ndarray, conf: float = 0.25) -> list[Detection]:
        boxed, ratio, pad = letterbox(rgb, self.size)
        tensor = (boxed.astype(np.float32) / 255.0).transpose(2, 0, 1)[None]
        with self._lock:
            raw = self._compiled(tensor)[self._compiled.output(0)]
        return decode(raw, self.names, ratio, pad, rgb.shape[:2], conf=conf)

    def info(self) -> dict:
        return {"status": STATUS, "classes": self.names, "input_size": self.size, "weights_sha256": self.sha256, "promoted": False}
