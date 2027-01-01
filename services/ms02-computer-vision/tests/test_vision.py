"""Offline checks for the MS02 API, spatial output and model residency."""

import base64
import hashlib
import io
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from starlette.websockets import WebSocketDisconnect
from vq360_jwt_contract import InvalidAccessToken, PrincipalType

service = Path(__file__).resolve().parents[1]
sys.path.extend([str(service), str(service / "src"), str(service / "benchmark")])
from ms02_vision import model_store  # noqa: E402
from ms02_vision.api import create_app  # noqa: E402
from ms02_vision.application import Vision  # noqa: E402
from ms02_vision.domain import Decision, VisionError  # noqa: E402
from ms02_vision.imaging import geometry  # noqa: E402
from ms02_vision.settings import Settings  # noqa: E402


class StubCandidate:
    def predict(self, pixels):
        np.testing.assert_array_equal(pixels[:, :, 0], pixels[:, :, 1])
        spatial = SimpleNamespace(numpy=lambda: np.array([[0, 1], [2, 3]]))
        return SimpleNamespace(pred_score=np.array([.5]), anomaly_map=spatial)


class StubVerifier:
    def verify(self, token):
        if token not in {"read", "create"}:
            raise InvalidAccessToken()
        return SimpleNamespace(kind=PrincipalType.USER, permissions={f"inspections:{token}"})


@pytest.fixture
def models(tmp_path, monkeypatch):
    data = b"synthetic state consumed by stub only"
    digest = hashlib.sha256(data).hexdigest()
    catalogue = {"configuration": {"size": 2}, "runs": []}
    for product in ("bottle", "metal_nut", "screw"):
        (tmp_path / f"{product}.pt").write_bytes(data)
        catalogue["runs"].append({"request": {"product": product, "model": "patchcore", "hyperparameters": {}},
                                  "release": {"versions": {"gold": "version"}}, "run_id": "run",
                                  "threshold": .5, "pixel_threshold": 1.5,
                                  "artifact_sha256": {"model.pt": {"sha256": digest}}})
    manifest = json.dumps(catalogue).encode()
    (tmp_path / "frozen-l08.json").write_bytes(manifest)
    monkeypatch.setattr(model_store, "FROZEN_SHA256", hashlib.sha256(manifest).hexdigest())
    return tmp_path


@pytest.fixture
def client(models):
    settings = Settings(model_dir=models, max_dimension=64, max_pixels=256, max_bytes=1024)
    vision = Vision(settings, model_store.ModelStore(models, 1, lambda *_: StubCandidate()))
    with TestClient(create_app(settings, vision=vision, verifier=StubVerifier()), base_url="http://localhost") as api:
        yield api


def png(mode="L", size=(9, 5)):
    data = io.BytesIO()
    Image.new(mode, size).save(data, format="PNG")
    return data.getvalue()


def analysis(client, category="bottle", data=None, token="create"):
    return client.post(f"/v1/products/{category}/analyses", content=data if data is not None else png(),
                       headers={"Content-Type": "image/png", "Authorization": f"Bearer {token}"})


def test_connected_regions_are_eight_connected_and_boxes_are_half_open():
    mask = np.zeros((5, 7), dtype=bool)
    mask[0, 0] = mask[1, 1] = mask[2, 2] = mask[3, 5] = True
    result = geometry(mask)
    assert result["affected_fraction"] == 4 / 35
    assert result["region_count"] == 2
    assert result["largest_region_area_px"] == 3
    assert result["regions"] == [{"area_px": 3, "bbox_xyxy": [0, 0, 3, 3], "centroid_xy": [1, 1]},
                                 {"area_px": 1, "bbox_xyxy": [5, 3, 6, 4], "centroid_xy": [5, 3]}]
    assert geometry(np.zeros_like(mask))["regions"] == []


@pytest.mark.parametrize("mode", ["RGB", "L"])
def test_location_and_mask_align_with_source_dimensions(client, mode):
    response = analysis(client, data=png(mode))
    assert response.status_code == 200
    result = response.json()
    assert result["decision"] == Decision.EXPERIMENTAL_NO_ANOMALY
    assert not result["above_threshold"]
    assert result["image_mode"] == mode
    assert result["defect_type"] == "unknown"
    assert result["segmentation"] == "experimental"
    assert result["business_severity"] == "undetermined"
    for field in ("heatmap_png_base64", "overlay_png_base64", "mask_png_base64"):
        with Image.open(io.BytesIO(base64.b64decode(result[field]))) as image:
            assert image.size == (9, 5)
    expected = np.asarray(Image.fromarray(np.array([[0, 1], [2, 3]], dtype=np.float32)).resize(
        (9, 5), Image.Resampling.BILINEAR,
    )) > 1.5
    with Image.open(io.BytesIO(base64.b64decode(result["mask_png_base64"]))) as mask:
        np.testing.assert_array_equal(np.asarray(mask), expected)


def test_screw_always_requires_review(client):
    body = analysis(client, category="screw").json()
    assert not body["above_threshold"]
    assert body["decision"] == Decision.HUMAN_REVIEW_REQUIRED
    assert body["qualification"] == "predictive_no_go"


@pytest.mark.parametrize(("token", "code"), [("read", 4403), ("bad", 4401)])
def test_live_requires_an_audience_authorized_to_create_inspections(client, token, code):
    with client.websocket_connect("ws://localhost/v1/live", headers={"Origin": "https://127.0.0.1:8443"}) as socket:
        socket.send_json({"token": token})
        with pytest.raises(WebSocketDisconnect) as denied:
            socket.receive_json()
        assert denied.value.code == code


def test_live_rejects_cross_origin_and_processes_valid_frames_sequentially(client):
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("ws://localhost/v1/live", headers={"Origin": "https://outside.invalid"}):
            pytest.fail("Unexpected origin was accepted")
    with client.websocket_connect("ws://localhost/v1/live", headers={"Origin": "https://127.0.0.1:8443"}) as socket:
        socket.send_json({"token": "create"})
        assert socket.receive_json() == {"status": "ready"}
        socket.send_bytes(b"incorrect image")
        assert socket.receive_json()["status"] == "error"
        socket.send_bytes(png())
        assert socket.receive_json()["status"] == "unknown"


@pytest.mark.parametrize(("category", "data", "code"), [
    ("unknown", png(), 404), ("bottle", b"not an image", 422), ("bottle", png(size=(65, 1)), 413),
    ("bottle", png(size=(17, 17)), 413), ("bottle", png("RGBA"), 415), ("bottle", b"x" * 1025, 413),
])
def test_invalid_inputs(client, category, data, code):
    assert analysis(client, category, data).status_code == code


def test_api_security_and_public_health(client):
    for path in ("/health/live", "/health/ready"):
        assert client.get(path).json() == {"status": "ok"}
    assert client.get("/v1/models").status_code == 401
    assert client.get("/v1/models", headers={"Authorization": "Bearer read"}).status_code == 200
    assert analysis(client, token="read").status_code == 403
    assert analysis(client, token="bad").status_code == 401
    assert client.post("/v1/products/bottle/analyses", content=b"https://invalid",
                       headers={"Authorization": "Bearer create"}).status_code == 415
    post = client.get("/openapi.json").json()["paths"]["/v1/products/{product}/analyses"]["post"]
    assert post["requestBody"]["content"]["image/png"]["schema"]["format"] == "binary"
    assert post["security"] == [{"HTTPBearer": []}]


def test_cache_serializes_load_evicts_and_revalidates(models):
    loaded = []

    def loader(spec, _data):
        loaded.append(spec.product)
        return StubCandidate()

    store = model_store.ModelStore(models, 1, loader)
    pixels = np.zeros((2, 2, 3), dtype=np.uint8)
    with ThreadPoolExecutor(4) as pool:
        inputs = [pool.submit(store.infer, store.spec("bottle"), pixels) for _ in range(8)]
        assert all(item.result()[0] == .5 for item in inputs)
    assert loaded == ["bottle"]
    store.infer(store.spec("metal_nut"), pixels)
    store.infer(store.spec("bottle"), pixels)
    assert loaded == ["bottle", "metal_nut", "bottle"]
    (models / "metal_nut.pt").write_bytes(b"corrupted")
    with pytest.raises(VisionError, match="model_unavailable"):
        store.infer(store.spec("metal_nut"), pixels)
    assert not store.ready
