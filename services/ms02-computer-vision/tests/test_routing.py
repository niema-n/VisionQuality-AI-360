# ruff: noqa: E501
"""YOLO -> anomaly-model routing: abstention by default, qualification gate, never a conformity claim."""

import io
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

service = Path(__file__).resolve().parents[1]
sys.path.extend([str(service), str(service / "src"), str(service / "benchmark")])
from ms02_vision import routing  # noqa: E402

CAT = {
    "metal_nut": {"product": "metal_nut", "available": True, "qualification": "experimental_candidate"},
    "screw": {"product": "screw", "available": True, "qualification": "predictive_no_go"},
    "bottle": {"product": "bottle", "available": True, "qualification": "experimental_candidate"},
}
BOX = (10.0, 10.0, 210.0, 210.0)


def decide(label="Nut", conf=0.9, box=BOX, declared="metal_nut", catalogue=CAT, **kw):
    return routing.decide(label, conf, box, declared_product=declared, catalogue=catalogue, **kw)


def test_only_a_declared_qualified_matching_product_is_analysed():
    assert decide() == routing.Route("analyze", "metal_nut", "eligible")
    assert decide(declared=None).reason == "part_identity_unconfirmed"  # a generic Nut is not the trained part
    assert decide(declared="bottle").reason == "declared_product_mismatch"
    assert decide(conf=0.3).reason == "low_detection_confidence"
    assert decide(box=(0.0, 0.0, 30.0, 300.0)).reason == "crop_too_small"
    assert decide(label="Gizmo").reason == "unknown_detector_class"


def test_classes_without_a_model_and_unqualified_models_abstain():
    assert decide(label="Bolt", declared=None).reason == "no_anomaly_model"
    assert decide(label="Washer", declared="washer").reason == "no_anomaly_model"
    # Screw: predictive_no_go in the catalogue => abstain even when the operator declares it
    route = decide(label="Screw", declared="screw")
    assert (route.action, route.reason) == ("abstain", "model_not_qualified")
    # unknown qualification string or missing/unavailable model never analyse
    for entry in ({"available": True, "qualification": "something_new"}, {"available": False, "qualification": "experimental_candidate"}, None):
        cat = {} if entry is None else {"metal_nut": {"product": "metal_nut", **entry}}
        assert decide(catalogue=cat).action == "abstain"


def png_image():
    return Image.new("RGB", (320, 240), "gray")


def test_route_image_calls_the_model_only_for_eligible_boxes_and_never_claims_conformity():
    calls = []

    def analyze(product, picture):
        calls.append((product, Image.open(io.BytesIO(picture)).size))
        return {"decision": "experimental_no_anomaly", "raw_score": 1.2, "image_threshold": 2.0, "qualification": "experimental_candidate", "model_version": "v", "registry_version": 1}

    dets = [{"label": "Nut", "confidence": 0.95, "bbox_xyxy": (20, 20, 120, 120)}, {"label": "Screw", "confidence": 0.9, "bbox_xyxy": (150, 20, 250, 120)},
            {"label": "Bolt", "confidence": 0.8, "bbox_xyxy": (20, 130, 120, 230)}]
    out = routing.route_image(png_image(), dets, declared_product="metal_nut", catalogue=CAT, analyze=analyze)
    assert calls == []  # three confident objects in the frame: the whole-frame model would see the wrong framing => abstain
    assert {i["reason"] for i in out["items"] if i["label"] == "Nut"} == {"framing_mismatch_multiple_objects"}
    single = routing.route_image(png_image(), [{"label": "Nut", "confidence": 0.95, "bbox_xyxy": (40, 30, 280, 210)}], declared_product="metal_nut", catalogue=CAT, analyze=analyze)
    assert [c[0] for c in calls] == ["metal_nut"] and calls[0][1] == (320, 240)  # the WHOLE frame, not the crop
    assert single["items"][0]["outcome"] == "no_anomaly_signal_experimental"
    assert out["conformity_claimed"] is False and out["scope"] == "experimental_signal_only" and single["conformity_claimed"] is False
    by = {i["label"]: i for i in out["items"]}
    assert (by["Screw"]["outcome"], by["Screw"]["reason"]) == ("abstained", "declared_product_mismatch")  # metal_nut was declared
    assert (by["Bolt"]["outcome"], by["Bolt"]["reason"]) == ("abstained", "no_anomaly_model")
    small = routing.route_image(png_image(), [{"label": "Nut", "confidence": 0.95, "bbox_xyxy": (10, 10, 80, 80)}], declared_product="metal_nut", catalogue=CAT, analyze=analyze)
    assert small["items"][0]["reason"] == "framing_mismatch_object_too_small" and len(calls) == 1
    crop_policy = {**routing.DEFAULT_POLICY, "framing": {"mode": "crop"}}
    routing.route_image(png_image(), [{"label": "Nut", "confidence": 0.95, "bbox_xyxy": (20, 20, 120, 120)}], declared_product="metal_nut", catalogue=CAT, analyze=analyze, policy=crop_policy)
    assert calls[-1][1] == (120, 120)  # crops stay available only by explicit policy for a model qualified on crops
    blob = json.dumps(out).lower()
    assert "conforme" not in blob and "conforming" not in blob and '"good"' not in blob


def test_outcomes_map_without_a_conforming_state_and_model_failures_abstain():
    assert routing.interpret({"decision": "experimental_anomaly"}) == "anomaly_suspected"
    assert routing.interpret({"decision": "human_review_required"}) == "human_review_required"
    assert routing.interpret({"decision": "whatever"}) == "human_review_required"  # unknown answers never become good news

    def boom(product, crop):
        raise RuntimeError("model crashed")

    out = routing.route_image(png_image(), [{"label": "Nut", "confidence": 0.9, "bbox_xyxy": (20, 20, 120, 120)}], declared_product="metal_nut", catalogue=CAT, analyze=boom)
    assert out["items"][0]["outcome"] == "abstained" and out["items"][0]["reason"] == "analysis_failed" and out["analysed"] == 0


def test_too_many_objects_keeps_the_most_confident_and_abstains_on_the_rest():
    dets = [{"label": "Bolt", "confidence": 0.99 - i / 100, "bbox_xyxy": (0, 0, 100, 100)} for i in range(10)]
    out = routing.route_image(png_image(), dets, declared_product=None, catalogue=CAT, analyze=lambda *_: {})
    assert [i["reason"] for i in out["items"][:8]] == ["no_anomaly_model"] * 8
    assert [i["reason"] for i in out["items"][8:]] == ["too_many_objects"] * 2


def test_endpoint_routes_through_the_api_and_rejects_bad_parameters():
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from vq360_jwt_contract import InvalidAccessToken, PrincipalType  # noqa: PLC0415

    from ms02_vision import detection
    from ms02_vision.api import create_app
    from ms02_vision.settings import Settings

    class Verifier:
        def verify(self, token):
            if token != "create":
                raise InvalidAccessToken()
            return SimpleNamespace(kind=PrincipalType.USER, permissions={"inspections:create"})

    class Detector:
        single = True

        def detect(self, rgb, conf=0.25):
            return [detection.Detection("Nut", 0.9, (20.0, 20.0, 300.0, 220.0))] if self.single else [detection.Detection("Nut", 0.9, (20.0, 20.0, 120.0, 120.0)), detection.Detection("Screw", 0.9, (150.0, 20.0, 250.0, 120.0))]

        def info(self):
            return {"status": detection.STATUS, "promoted": False, "weights_sha256": "0" * 64}

    class Vision:
        models = SimpleNamespace(ready=True)

        def catalogue(self):
            return list(CAT.values())

        def analyze(self, product, data, visuals):
            assert product == "metal_nut" and visuals is False
            return {"decision": "experimental_anomaly", "raw_score": 3.0, "image_threshold": 2.0, "qualification": "experimental_candidate"}

    png = io.BytesIO()
    png_image().save(png, "PNG")
    headers = {"Authorization": "Bearer create", "Content-Type": "image/png"}
    settings = Settings()
    with TestClient(create_app(settings, vision=Vision(), verifier=Verifier(), detector=Detector()), base_url="http://localhost") as api:
        assert api.post("/v1/routings", content=png.getvalue(), headers={"Content-Type": "image/png"}).status_code == 401
        body = api.post("/v1/routings?declared_product=metal_nut", content=png.getvalue(), headers=headers).json()
        assert body["conformity_claimed"] is False and body["promoted"] is False
        assert {i["label"]: i["outcome"] for i in body["items"]} == {"Nut": "anomaly_suspected"}
        undeclared = api.post("/v1/routings", content=png.getvalue(), headers=headers).json()
        assert all(i["outcome"] == "abstained" for i in undeclared["items"])  # nothing declared => nothing analysed
        assert api.post("/v1/routings?declared_product=Bad%20Name", content=png.getvalue(), headers=headers).status_code == 422
        assert api.post("/v1/routings?confidence=0.99", content=png.getvalue(), headers=headers).status_code == 422
    with TestClient(create_app(settings, vision=Vision(), verifier=Verifier()), base_url="http://localhost") as api:
        assert api.post("/v1/routings", content=png.getvalue(), headers=headers).status_code == 404  # absent without a detector
