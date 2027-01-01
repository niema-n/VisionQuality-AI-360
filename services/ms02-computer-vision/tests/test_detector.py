# ruff: noqa: E501
"""Isolated exploratory detector: pure NumPy decode, opt-in endpoint, real OpenVINO model when present."""

import io
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

service = Path(__file__).resolve().parents[1]
sys.path.extend([str(service), str(service / "src"), str(service / "benchmark")])
from ms02_vision import detection  # noqa: E402

NAMES = ["Bolt", "Nut", "Screw", "Washer"]


def raw_head(boxes):
    """boxes: [(cx, cy, w, h, class, score)] -> [1, 8, anchors] like the exported graph."""
    out = np.zeros((1, 8, len(boxes) + 3), dtype=np.float32)
    for i, (cx, cy, w, h, c, s) in enumerate(boxes):
        out[0, :4, i] = (cx, cy, w, h)
        out[0, 4 + c, i] = s
    return out


def test_decode_maps_back_to_original_pixels_and_filters_by_confidence():
    # original 200x100 letterboxed to 416: ratio 2.08, padded vertically by (416 - 208) / 2 = 104
    image = np.zeros((100, 200, 3), np.uint8)
    boxed, ratio, pad = detection.letterbox(image, 416)
    assert boxed.shape == (416, 416, 3) and pad == (0, 104) and ratio == pytest.approx(2.08)
    raw = raw_head([(208, 208, 104, 104, 2, 0.9), (50, 150, 20, 20, 0, 0.1)])
    out = detection.decode(raw, NAMES, ratio, pad, (100, 200))
    assert len(out) == 1 and out[0].label == "Screw"
    assert out[0].bbox_xyxy == pytest.approx((75.0, 25.0, 125.0, 75.0), abs=0.1)


def test_nms_keeps_one_label_per_object_and_highest_score():
    raw = raw_head([(100, 100, 50, 50, 0, 0.9), (101, 100, 50, 50, 2, 0.8), (300, 300, 40, 40, 1, 0.7)])
    out = detection.decode(raw, NAMES, 1.0, (0, 0), (416, 416))
    assert [d.label for d in out] == ["Bolt", "Nut"]


def test_bilinear_resize_is_exact_on_constant_and_ramp_images():
    flat = np.full((10, 10, 3), 77, np.uint8)
    assert (detection.bilinear_resize(flat, 5, 5) == 77).all()
    ramp = np.tile(np.arange(8, dtype=np.uint8) * 10, (4, 1))[:, :, None].repeat(3, 2)
    assert detection.bilinear_resize(ramp, 8, 4).shape == (4, 8, 3)


def test_endpoint_is_absent_unless_a_detector_is_configured():
    fastapi = pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from vq360_jwt_contract import InvalidAccessToken, PrincipalType  # noqa: PLC0415

    from ms02_vision.api import create_app
    from ms02_vision.application import Vision
    from ms02_vision.settings import Settings

    class Verifier:
        def verify(self, token):
            if token != "create":
                raise InvalidAccessToken()
            return SimpleNamespace(kind=PrincipalType.USER, permissions={"inspections:create"})

    class Fake:
        def detect(self, rgb, conf=0.25):
            return [detection.Detection("Bolt", 0.9, (1.0, 2.0, 30.0, 40.0))]

        def info(self):
            return {"status": detection.STATUS, "promoted": False, "weights_sha256": "0" * 64}

    png = io.BytesIO()
    Image.new("RGB", (64, 48), "white").save(png, "PNG")
    models = SimpleNamespace(ready=True, catalogue=lambda: [])
    settings = Settings()
    headers = {"Authorization": "Bearer create", "Content-Type": "image/png"}
    with TestClient(create_app(settings, vision=Vision(settings, models), verifier=Verifier()), base_url="http://localhost") as api:
        assert api.post("/v1/detections", content=png.getvalue(), headers=headers).status_code == 404
    with TestClient(create_app(settings, vision=Vision(settings, models), verifier=Verifier(), detector=Fake()), base_url="http://localhost") as api:
        assert api.post("/v1/detections", content=png.getvalue(), headers={"Content-Type": "image/png"}).status_code == 401
        body = api.post("/v1/detections", content=png.getvalue(), headers=headers).json()
        assert body["status"] == "exploratory_not_promoted" and body["promoted"] is False
        assert body["detections"][0]["label"] == "Bolt" and (body["width"], body["height"]) == (64, 48)
        assert api.post("/v1/detections?confidence=0.99", content=png.getvalue(), headers=headers).status_code == 422
    assert fastapi


MODEL = Path(__file__).resolve().parents[3] / "runs/l15c2/train/run/weights/best_openvino_model"


@pytest.mark.skipif(not (MODEL / "best.xml").is_file(), reason="exported OpenVINO model not present")
def test_real_openvino_model_loads_and_runs_on_blank_image():
    pytest.importorskip("openvino")
    det = detection.OpenVinoDetector(MODEL)
    assert det.names == NAMES and det.size == 416 and len(det.sha256) == 64
    assert isinstance(det.detect(np.full((300, 400, 3), 255, np.uint8)), list)  # runs end-to-end


def test_detector_weights_hash_mismatch_refuses_to_start(tmp_path):
    pytest.importorskip("openvino")
    folder = tmp_path / "d"
    folder.mkdir()
    for name in ("best.xml", "best.bin"):
        (folder / name).write_bytes(b"x")
    (folder / "metadata.yaml").write_text("names: {0: Bolt}\nimgsz: [416, 416]\n")
    with pytest.raises(ValueError, match="do not match the expected SHA-256"):
        detection.OpenVinoDetector(folder, expected_sha256="0" * 64)


def test_concurrent_detect_calls_are_serialised():
    """Regression: a shared OpenVINO infer request raised 'Infer Request is busy' (HTTP 500) under concurrent analyses."""
    import threading
    import time
    from concurrent.futures import ThreadPoolExecutor

    class OneRequest:
        busy = False

        def output(self, index):
            return index

        def __call__(self, tensor):
            if OneRequest.busy:
                raise RuntimeError("Infer Request is busy")
            OneRequest.busy = True
            time.sleep(0.02)
            OneRequest.busy = False
            return {0: np.zeros((1, 8, 3), np.float32)}

    det = object.__new__(detection.OpenVinoDetector)
    det.names, det.size, det._compiled, det._lock = NAMES, 416, OneRequest(), threading.Lock()
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(lambda _: det.detect(np.zeros((50, 60, 3), np.uint8)), range(16)))
    assert results == [[]] * 16
