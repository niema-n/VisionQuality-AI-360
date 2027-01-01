"""The guided capture page's server enforces the capture rules and writes a manifest that validates."""

import csv
import hashlib
import importlib.util
import json
import struct
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

TOOLS = Path(__file__).parents[1] / "tools"
SPEC = importlib.util.spec_from_file_location("webcam_capture_server", TOOLS / "webcam_capture_server.py")
cs = importlib.util.module_from_spec(SPEC)
sys.modules["webcam_capture_server"] = cs
SPEC.loader.exec_module(cs)
wc = cs.wc

CONSTANTS = {"operator": "QA", "camera_id": "cam-test", "lighting": "diffuse", "background": "matte grey",
             "consent_ref": "CONSENT-TEST", "lot_id": "PILOT", "exposure_ms": "auto", "white_balance_k": "auto",
             "focus_locked": "no", "scale_target_outside_boxes": "yes"}  # fmt: skip


def fake_jpeg(seed, width=1280, height=720):
    """A byte string with a valid JPEG header (SOI, SOF0 with the size) that is enough for the size and hash checks."""
    sof = b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, height, width, 1) + b"\x01\x11\x00"
    return b"\xff\xd8" + sof + bytes((seed * 7 + i) % 251 for i in range(300)) + b"\xff\xd9"


def dhash(seed):
    return f"{(seed * 0x9E3779B97F4A7C15) % (1 << 64):016x}"


def meta(part, scene="single", shot="top", seed=1, **over):
    metrics = {"blur": 120.0, "brightness": 120.0, "clipped": 0.0, "dhash": dhash(seed)}
    base = {"part_id": part, "scene": scene, "shot": shot, "metrics": metrics, "width": 1280, "height": 720,
            "track": {"label": "Real Camera"}, "auto": True, "parts_in_scene": []}
    return base | over


@pytest.fixture
def session(tmp_path):
    plan = wc.make_pilot_plan(1)
    first = next(p["session_id"] for p in plan)
    return cs.CaptureSession(plan, first, tmp_path / "captures", tmp_path / "manifests", CONSTANTS, angles=2)


def part_of(session, klass=None):
    return next(p for p in session.parts if klass is None or p["class"] == klass)


def test_an_accepted_shot_is_saved_hashed_and_written_to_the_manifest(session):
    part = part_of(session)
    jpeg = fake_jpeg(1)
    result = session.accept(meta(part["part_id"]), jpeg)
    saved = session.dir / result["file"]
    assert saved.read_bytes() == jpeg and result["sha256"] == hashlib.sha256(jpeg).hexdigest()
    rows = list(csv.DictReader(session.manifest_path.open(encoding="utf-8")))
    assert rows[0]["part_id"] == part["part_id"] and rows[0]["scene_type"] == "single"
    assert rows[0]["classes_present"] == part["class"] and rows[0]["sha256"] == result["sha256"]
    assert rows[0]["resolution"] and rows[0]["consent_ref"] == "CONSENT-TEST" and rows[0]["notes"] == "guided:top"
    assert json.loads(session.events_path.read_text().splitlines()[0])["auto"] is True


@pytest.mark.parametrize("change,reason", [
    ({"metrics": {"blur": 10.0, "brightness": 120.0, "clipped": 0.0, "dhash": dhash(2)}}, "blurred"),
    ({"metrics": {"blur": 120.0, "brightness": 20.0, "clipped": 0.0, "dhash": dhash(2)}}, "brightness"),
    ({"metrics": {"blur": 120.0, "brightness": 250.0, "clipped": 0.0, "dhash": dhash(2)}}, "brightness"),
    ({"metrics": {"blur": 120.0, "brightness": 120.0, "clipped": 0.3, "dhash": dhash(2)}}, "saturated"),
    ({"metrics": {"blur": 120.0}}, "missing measurement"),
    ({"scene": "weird"}, "unknown scene"),
    ({"part_id": "NUT-999"}, "not in session"),
    ({"track": {"label": "fake_device_0"}}, "fake device"),
])
def test_each_rule_refuses_before_saving(session, change, reason):
    part = part_of(session)
    with pytest.raises(cs.Refused, match=reason):
        session.accept(meta(part["part_id"], seed=2) | change, fake_jpeg(2))
    assert not list(session.dir.glob("*.jpg")) and not session.events


def test_small_images_non_jpeg_exact_and_near_duplicates_are_refused(session):
    part = part_of(session)
    with pytest.raises(cs.Refused, match="shortest side"):
        session.accept(meta(part["part_id"]), fake_jpeg(1, 640, 480))
    assert not list(session.dir.glob("*.jpg")), "a too small file is removed again"
    with pytest.raises(cs.Refused, match="not a JPEG"):
        session.accept(meta(part["part_id"]), b"GIF89a....")
    session.accept(meta(part["part_id"], seed=1), fake_jpeg(1))
    with pytest.raises(cs.Refused, match="byte-identical"):
        session.accept(meta(part["part_id"], shot="side", seed=5), fake_jpeg(1))
    near = meta(part["part_id"], shot="side", seed=1)
    near["metrics"]["dhash"] = f"{int(dhash(1), 16) ^ 0b11:016x}"
    with pytest.raises(cs.Refused, match="near duplicate"):
        session.accept(near, fake_jpeg(9))
    session.accept(meta(part["part_id"], shot="side", seed=3), fake_jpeg(3))


def test_a_fake_device_is_accepted_only_when_the_test_flag_is_given(tmp_path):
    plan = wc.make_pilot_plan(1)
    sid = plan[0]["session_id"]
    allowed = cs.CaptureSession(plan, sid, tmp_path / "c", tmp_path / "m", CONSTANTS, allow_fake_device=True)
    part = allowed.parts[0]["part_id"]
    assert allowed.accept(meta(part, track={"label": "fake_device_0"}), fake_jpeg(4))["file"]


def test_the_guided_shot_list_produces_a_session_that_passes_validate_and_the_plan(tmp_path):
    plan = wc.make_pilot_plan(10, parts_per_session=12)
    sid = plan[0]["session_id"]
    session = cs.CaptureSession(plan, sid, tmp_path / "c", tmp_path / "m", CONSTANTS, angles=4)
    seed = 0
    for part in session.parts:
        for angle in session.angles:
            seed += 1
            session.accept(meta(part["part_id"], shot=angle["id"], seed=seed), fake_jpeg(seed))
    state = session.state()
    assert state["mix"]["multi_pct"] < 40, "the single shots alone do not meet the mix, the scene shots must"
    for shot in state["scene_shots"]:
        for number in range(shot["count"]):
            seed += 1
            part = None if shot["scene"] == "empty" else session.parts[number % len(session.parts)]["part_id"]
            session.accept(meta(part, scene=shot["scene"], shot=f"{shot['scene']}{number + 1}", seed=seed,
                                parts_in_scene=[p["part_id"] for p in session.parts[:3]]), fake_jpeg(seed))
    state = session.state()
    assert state["problems"] == [], state["problems"][:3]
    assert state["mix"]["empty_pct"] >= 10 and state["mix"]["multi_pct"] >= 40
    assert wc.validate(wc.read_manifest(session.manifest_path), session.dir)["ok"]


def test_required_scenes_meet_the_manifest_rules_for_any_session_size():
    for singles in (1, 8, 24, 48, 100):
        multi, empty = cs.required_scenes(singles)
        total = singles + multi + empty
        assert multi >= 0.4 * total and empty >= 0.1 * total


def request(url, path, token="", data=None, headers=None):
    req = urllib.request.Request(url + path, data=data, headers={"X-Token": token, **(headers or {})})
    try:
        with urllib.request.urlopen(req) as reply:  # noqa: S310
            return reply.status, reply.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


def test_the_http_layer_needs_the_token_and_the_local_origin_and_serves_the_page(session):
    server, token = cs.serve(session, port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}"
    try:
        assert request(url, "/")[0] == 403 and request(url, "/api/state")[0] == 403
        status, body = request(url, f"/?t={token}")
        assert status == 200 and b"Capture guid" in body
        assert b"https://" not in body and b"src=\"http" not in body, "the page loads nothing from outside"
        assert request(url, "/api/state", token)[0] == 200
        assert request(url, "/api/state", token, headers={"Origin": "http://evil.example"})[0] == 403
        part = part_of(session)["part_id"]
        sent = urllib.parse.quote(json.dumps(meta(part)))
        status, body = request(url, "/api/capture", token, data=fake_jpeg(1), headers={"X-Meta": sent})
        assert status == 201 and json.loads(body)["file"].endswith(".jpg")
        status, body = request(url, "/api/capture", token, data=fake_jpeg(1), headers={"X-Meta": sent})
        assert status == 422 and "byte-identical" in json.loads(body)["reason"]
        assert request(url, "/api/capture", "wrong", data=fake_jpeg(2), headers={"X-Meta": sent})[0] == 403
        assert request(url, "/api/capture", token, data=b"x", headers={"X-Meta": "{not json"})[0] == 400
    finally:
        server.shutdown()
        server.server_close()
