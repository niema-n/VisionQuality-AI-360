# ruff: noqa: E501
"""L16.1 - MS02 telemetry: protected /metrics, analysis/detection/error counters, bounded labels."""

import io
import sys
from pathlib import Path
from types import SimpleNamespace

from PIL import Image

service = Path(__file__).resolve().parents[1]
sys.path.extend([str(service), str(service / "src")])
SCRAPE = "m" * 48
PNG = io.BytesIO()
Image.new("RGB", (64, 48), "white").save(PNG, "PNG")


def app_client(monkeypatch, tmp_path, *, token=True):
    from fastapi.testclient import TestClient
    from vq360_jwt_contract import InvalidAccessToken, PrincipalType

    from ms02_vision import detection
    from ms02_vision.api import create_app
    from ms02_vision.application import Vision
    from ms02_vision.settings import Settings

    if token:
        (tmp_path / "t").write_text(SCRAPE)
        monkeypatch.setenv("VQ360_METRICS_TOKEN_FILE", str(tmp_path / "t"))
    else:
        monkeypatch.delenv("VQ360_METRICS_TOKEN_FILE", raising=False)

    class Verifier:
        def verify(self, value):
            if value != "create":
                raise InvalidAccessToken()
            return SimpleNamespace(kind=PrincipalType.USER, permissions={"inspections:create"})

    class Fake:
        def detect(self, rgb, conf=0.25):
            return [detection.Detection("Bolt", 0.9, (1.0, 2.0, 30.0, 40.0)), detection.Detection("Washer", 0.8, (5.0, 5.0, 9.0, 9.0))]

        def info(self):
            return {"status": detection.STATUS, "promoted": False, "weights_sha256": "0" * 64}

    models = SimpleNamespace(ready=True, catalogue=lambda: [])
    settings = Settings()
    return TestClient(create_app(settings, vision=Vision(settings, models), verifier=Verifier(), detector=Fake()), base_url="http://localhost")


def test_metrics_is_closed_without_token_and_protected_with_one(monkeypatch, tmp_path):
    with app_client(monkeypatch, tmp_path, token=False) as api:
        assert api.get("/metrics", headers={"Authorization": f"Bearer {SCRAPE}"}).status_code == 404
    with app_client(monkeypatch, tmp_path) as api:
        assert api.get("/metrics").status_code == 401
        assert api.get("/metrics", headers={"Authorization": "Bearer create"}).status_code == 401  # a user JWT is no scrape token
        assert api.get("/metrics", headers={"Authorization": f"Bearer {SCRAPE}"}).status_code == 200


def test_detections_errors_and_http_metrics(monkeypatch, tmp_path):
    headers = {"Authorization": "Bearer create", "Content-Type": "image/png"}
    with app_client(monkeypatch, tmp_path) as api:
        assert api.post("/v1/detections", content=PNG.getvalue(), headers=headers).status_code == 200
        assert api.post("/v1/detections?confidence=0.99", content=PNG.getvalue(), headers=headers).status_code == 422
        assert api.post("/v1/detections", content=PNG.getvalue(), headers={"Content-Type": "image/png"}).status_code == 401
        text = api.get("/metrics", headers={"Authorization": f"Bearer {SCRAPE}"}).text
    assert 'vq360_vision_detections_total{label="Bolt"} 1' in text and 'vq360_vision_detections_total{label="Washer"} 1' in text
    assert 'vq360_vision_errors_total{code="invalid_confidence"} 1' in text
    assert 'vq360_vision_errors_total{code="invalid_access_token"} 1' in text
    assert 'route="/v1/detections",status="200"} 1' in text and 'route="/v1/detections",status="401"} 1' in text
    assert "vq360_vision_models_ready 1" in text and SCRAPE not in text


def test_video_session_record_is_counted_by_origin_and_never_merged():
    from vq360_observability import new_registry

    from ms02_vision.telemetry import VisionTelemetry

    registry = new_registry()
    telemetry = VisionTelemetry(registry)
    telemetry.video_closed({"origin": "simulation", "end_reason": "client_closed", "frames_processed": 40, "frames_dropped": 3,
                            "tracks": [{}, {}], "abstentions": {"no_product": 2}})
    telemetry.video_closed({"origin": "physical_unverified", "end_reason": "token_rejected", "frames_processed": 5, "frames_dropped": 0, "tracks": []})
    telemetry.video_closed({"origin": "forged-origin", "end_reason": "x", "frames_processed": 1, "frames_dropped": 0, "tracks": []})
    text = registry.render()
    assert 'vq360_video_frames_processed_total{data_origin="simulation"} 40' in text
    assert 'vq360_video_frames_processed_total{data_origin="physical_unverified"} 5' in text
    assert 'vq360_video_frames_processed_total{data_origin="other"} 1' in text
    assert 'vq360_video_abstentions_total{data_origin="simulation",reason="no_product"} 2' in text
