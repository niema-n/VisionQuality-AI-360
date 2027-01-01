# ruff: noqa: E501
"""Video tracking WebSocket: JWT, origin, session isolation, overload, trace chain, abstention routing - with a scripted detector."""
import base64
import hashlib
import io
import json
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from threading import BoundedSemaphore, Event
from types import SimpleNamespace

import pytest
from PIL import Image

service = Path(__file__).resolve().parents[1]
sys.path.extend([str(service), str(service / "src"), str(service / "benchmark")])
pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402
from starlette.testclient import WebSocketDenialResponse  # noqa: E402
from starlette.websockets import WebSocketDisconnect  # noqa: E402
from vq360_jwt_contract import InvalidAccessToken, PrincipalType  # noqa: E402

from ms02_vision import live_tracking  # noqa: E402
from ms02_vision.api import create_app  # noqa: E402
from ms02_vision.application import Vision  # noqa: E402
from ms02_vision.detection import STATUS, Detection  # noqa: E402
from ms02_vision.domain import ModelSpec  # noqa: E402
from ms02_vision.settings import Settings  # noqa: E402

ORIGIN = {"Origin": "https://127.0.0.1:8443"}
URL = "ws://localhost/v1/live/tracking"


SESSION = "11111111-1111-4111-8111-111111111111"


def jwt_like(name="create", age=0.0, iat=None):
    """A token whose payload carries `iat` (the stub verifier below is what actually authenticates it)."""
    payload = base64.urlsafe_b64encode(json.dumps({"iat": time.time() - age if iat is None else iat}).encode()).decode().rstrip("=")
    return f"h.{payload}.{name}"


class Verifier:
    def __init__(self):
        self.calls, self.revoke_after = 0, None

    def verify(self, token):
        name = token.rsplit(".", 1)[-1]
        if name not in {"create", "create2", "read", "service"}:
            raise InvalidAccessToken()
        self.calls += 1
        if name == "create" and self.revoke_after is not None and self.calls > self.revoke_after:
            raise InvalidAccessToken()
        kind = PrincipalType.SERVICE if name == "service" else PrincipalType.USER
        permissions = {"inspections:create"} if name == "service" else {"inspections:create" if name.startswith("create") else f"inspections:{name}"}
        subject = {"service": "svc-1", "create2": "user-2"}.get(name, "user-1")
        return SimpleNamespace(kind=kind, permissions=permissions, subject=subject, session_id=SESSION)


class Detector:
    """Scripted: call n returns script[n % len(script)] (a list of Detection)."""

    def __init__(self, script):
        self.script, self.n = script, 0

    def detect(self, rgb, conf=0.25):
        out = self.script[self.n % len(self.script)]
        self.n += 1
        return out

    def info(self):
        return {"status": STATUS, "promoted": False, "weights_sha256": "a" * 64}


def png(size=(640, 480), colour="white"):
    out = io.BytesIO()
    Image.new("RGB", size, colour).save(out, "PNG")
    return out.getvalue()


def app(detector, verifier=None, concurrent=2):
    settings = Settings()
    specs = [(ModelSpec("metal_nut", "v", "r", "g", 1.0, 1.0, 64, {}, diagnostic_only=False), True), (ModelSpec("screw", "v", "r", "g", 1.0, 1.0, 64, {}, diagnostic_only=True), True)]
    vision = Vision(settings, SimpleNamespace(ready=True, catalogue=lambda: specs))
    application = create_app(settings, vision=vision, verifier=verifier or Verifier(), detector=detector)
    application.state.active = BoundedSemaphore(concurrent)
    return application


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(live_tracking, "MAX_FPS", 10_000.0)


def moving(label="Bolt", n=12):
    return [[Detection(label, 0.9, (100.0 + 6 * i, 200.0, 180.0 + 6 * i, 280.0))] for i in range(n)]


@contextmanager
def session(client, **extra):
    with client.websocket_connect(URL, headers=ORIGIN) as socket:  # closed on exit: an open socket would keep the server waiting
        socket.send_text(json.dumps({"token": jwt_like(), **extra}))
        yield socket, socket.receive_json()


def test_route_exists_only_with_a_detector():
    settings = Settings()
    vision = Vision(settings, SimpleNamespace(ready=True, catalogue=lambda: []))
    with TestClient(create_app(settings, vision=vision, verifier=Verifier()), base_url="http://localhost") as client, pytest.raises((WebSocketDisconnect, WebSocketDenialResponse)), client.websocket_connect(URL, headers=ORIGIN):
        pass


def test_session_tracks_counts_and_never_claims_conformity():
    with TestClient(app(Detector(moving())), base_url="http://localhost") as client, session(client, source="simulation") as (socket, ready):
        assert ready["status"] == "ready" and ready["conformity_claimed"] is False and ready["source_declared"] == "simulation" and ready["detector"]["promoted"] is False
        replies = []
        for _ in range(12):
            socket.send_bytes(png())
            replies.append(socket.receive_json())
        assert all(r["status"] == "tracking" and r["conformity_claimed"] is False and r["scope"] == "experimental_not_qualified" for r in replies)
        last = replies[-1]
        assert last["counts"]["unique_tracks_confirmed"] == 1 and last["tracks"][0]["id"] == 1 and last["tracks"][0]["label"] == "Bolt"
        assert last["tracks"][0]["route"] == {"action": "abstain", "product": None, "reason": "no_anomaly_model"} and last["tracks"][0]["outcome"] == "abstained"
        assert set(last["timing_ms"]) == {"decode", "detect", "track", "total"} and last["server_fps"] >= 0
        socket.send_text(json.dumps({"action": "end"}))
        summary = socket.receive_json()
        assert summary["status"] == "summary" and summary["frames_processed"] == 12 and summary["counts"]["unique_tracks_confirmed"] == 1 and summary["conformity_claimed"] is False


def routed(declared):
    script = [[Detection("Screw", 0.9, (100.0, 100.0, 300.0, 300.0)), Detection("Nut", 0.9, (350.0, 100.0, 550.0, 300.0))]] * 6
    with TestClient(app(Detector(script)), base_url="http://localhost") as client, session(client, declared_product=declared) as (socket, _):
        for _ in range(6):
            socket.send_bytes(png())
            last = socket.receive_json()
    return {t["label"]: t for t in last["tracks"]}


def test_routing_abstains_for_unqualified_models_and_only_flags_eligible_ones():
    by = routed("metal_nut")
    assert by["Screw"]["route"]["reason"] == "declared_product_mismatch" and by["Screw"]["outcome"] == "abstained"  # the declared product is metal_nut, not screw
    assert by["Nut"]["route"]["action"] == "analyze" and by["Nut"]["outcome"] == "eligible_not_run_in_stream"  # never analysed inside the stream
    assert routed("screw")["Screw"]["route"]["reason"] == "model_not_qualified"  # predictive_no_go abstains whatever is declared
    assert routed(None)["Screw"]["route"]["reason"] == "part_identity_unconfirmed"


def test_trace_chain_is_recomputable_and_summary_matches_its_head():
    frames = [png(colour=c) for c in ("white", "black", "red", "blue")]
    with TestClient(app(Detector(moving())), base_url="http://localhost") as client, session(client) as (socket, ready):
        chain = hashlib.sha256(f"vq360-tracking-session:{ready['session_id']}".encode()).hexdigest()
        for i, data in enumerate(frames, 1):
            socket.send_bytes(data)
            r = socket.receive_json()
            digest = json.dumps([[t["id"], t["label"], [round(v, 1) for v in t["bbox_xyxy"]], t["outcome"]] for t in r["tracks"]], separators=(",", ":"))
            chain = hashlib.sha256(f"{chain}|{i}|{hashlib.sha256(data).hexdigest()}|{digest}".encode()).hexdigest()
            assert r["trace"] == {"frame_sha256": hashlib.sha256(data).hexdigest(), "chain": chain}
        socket.send_text(json.dumps({"action": "end"}))
        assert socket.receive_json()["chain_head"] == chain


def test_sessions_are_isolated_in_ids_counts_and_chains():
    with TestClient(app(Detector(moving())), base_url="http://localhost") as client, session(client) as (a, ra), session(client) as (b, rb):
        for _ in range(8):
            a.send_bytes(png())
            last_a = a.receive_json()
        b.send_bytes(png())
        first_b = b.receive_json()
        assert ra["session_id"] != rb["session_id"] and last_a["counts"]["unique_tracks_confirmed"] == 1
        assert first_b["frame_index"] == 1 and first_b["counts"]["unique_tracks_confirmed"] == 0  # B knows nothing about A's tracks
        assert last_a["trace"]["chain"] != first_b["trace"]["chain"]


def test_handshake_refusals_origin_permission_token_and_shape():
    with TestClient(app(Detector(moving())), base_url="http://localhost") as client:
        with pytest.raises(WebSocketDisconnect) as e, client.websocket_connect(URL, headers={"Origin": "https://evil.example"}):
            pass
        assert e.value.code == 4403
        for payload, code in ((json.dumps({"token": jwt_like("read")}), 4403), (json.dumps({"token": jwt_like("bad")}), 4401), ("{}", 1003), (json.dumps({"token": jwt_like(), "source": "x"}), 1003), (json.dumps({"token": jwt_like(), "analyze": True}), 1003),
                              (json.dumps({"token": jwt_like(), "declared_product": "../x"}), 1003), (json.dumps({"token": jwt_like(), "line": {"axis": "z", "fraction": 0.5}}), 1003)):
            with client.websocket_connect(URL, headers=ORIGIN) as socket:
                socket.send_text(payload)
                with pytest.raises(WebSocketDisconnect) as denied:
                    socket.receive_json()
                assert denied.value.code == code


def test_a_revoked_token_stops_the_stream_on_the_next_frame():
    verifier = Verifier()
    with TestClient(app(Detector(moving()), verifier), base_url="http://localhost") as client, session(client) as (socket, _):
        socket.send_bytes(png())
        assert socket.receive_json()["status"] == "tracking"
        verifier.revoke_after = verifier.calls  # the identity authority now refuses this session
        socket.send_bytes(png())
        with pytest.raises(WebSocketDisconnect) as denied:
            socket.receive_json()
        assert denied.value.code == 4401


def test_rate_limit_sheds_frames_and_counts_them_never_queues(monkeypatch):
    monkeypatch.setattr(live_tracking, "MAX_FPS", 1.0)
    with TestClient(app(Detector(moving())), base_url="http://localhost") as client, session(client) as (socket, _):
        socket.send_bytes(png())
        assert socket.receive_json()["status"] == "tracking"
        socket.send_bytes(png())  # arrives within the same second
        assert socket.receive_json() == {"status": "dropped", "reason": "rate_limited", "dropped_frames": 1}
        socket.send_text(json.dumps({"action": "end"}))
        assert socket.receive_json()["frames_dropped"] == 1


def test_pipelined_frames_are_shed_only_the_newest_is_analysed():
    gate, entered = Event(), Event()

    class Blocking(Detector):
        def detect(self, rgb, conf=0.25):
            entered.set()
            gate.wait(10)
            return super().detect(rgb, conf)

    settings = Settings()
    vision = Vision(settings, SimpleNamespace(ready=True, catalogue=lambda: []))
    api = create_app(settings, vision=vision, verifier=Verifier(), detector=Blocking(moving()))
    with TestClient(api, base_url="http://localhost") as client, session(client) as (socket, _):
        socket.send_bytes(png())  # blocks inside the detector
        assert entered.wait(10)
        for colour in ("red", "green", "blue", "black"):  # four frames pile up while the analysis is busy
            socket.send_bytes(png(colour=colour))
        gate.set()
        replies = [socket.receive_json() for _ in range(5)]
        assert [r["status"] for r in replies] == ["tracking", "dropped", "dropped", "dropped", "tracking"]
        assert [r.get("reason") for r in replies if r["status"] == "dropped"] == ["stale_frame"] * 3
        assert replies[-1]["frame_index"] == 2 and replies[-1]["dropped_frames"] == 3  # only the newest of the burst was analysed
        socket.send_text(json.dumps({"action": "end"}))
        summary = socket.receive_json()
        assert summary["frames_processed"] == 2 and summary["frames_dropped"] == 3


def test_capacity_exhaustion_is_reported_without_queueing_and_the_session_survives():
    gate, entered = Event(), Event()

    class Blocking(Detector):
        def detect(self, rgb, conf=0.25):
            entered.set()
            gate.wait(10)
            return super().detect(rgb, conf)

    settings = Settings(concurrent_analyses=1)
    vision = Vision(settings, SimpleNamespace(ready=True, catalogue=lambda: []))
    api = create_app(settings, vision=vision, verifier=Verifier(), detector=Blocking(moving()))
    with TestClient(api, base_url="http://localhost") as client, session(client) as (first, _), session(client) as (second, _):
        first.send_bytes(png())  # holds the only analysis slot inside the detector
        assert entered.wait(10)
        second.send_bytes(png())
        assert second.receive_json() == {"status": "error", "code": "analysis_capacity_reached", "dropped_frames": 1}
        gate.set()
        assert first.receive_json()["status"] == "tracking"
        second.send_bytes(png())  # the slot is free again: the same session is served
        assert second.receive_json()["status"] == "tracking"
        second.send_text(json.dumps({"action": "end"}))
        assert second.receive_json()["frames_dropped"] == 1


def test_invalid_frames_and_messages_are_refused_without_crashing_the_service():
    with TestClient(app(Detector(moving())), base_url="http://localhost") as client:
        with session(client) as (socket, _):
            socket.send_bytes(b"not a png")
            assert socket.receive_json()["status"] == "error"
            socket.send_bytes(b"")
            with pytest.raises(WebSocketDisconnect) as denied:
                socket.receive_json()
            assert denied.value.code == 1009
        with session(client) as (socket2, _):
            socket2.send_text(json.dumps({"action": "rewind"}))
            with pytest.raises(WebSocketDisconnect) as denied:
                socket2.receive_json()
            assert denied.value.code == 1003


def test_a_closed_session_leaves_an_audit_line_without_token_or_image():
    import logging

    records = []

    class Catch(logging.Handler):
        def emit(self, record):
            records.append(record.getMessage())

    handler = Catch()
    live_tracking.log.addHandler(handler)
    try:
        with TestClient(app(Detector(moving())), base_url="http://localhost") as client, session(client, source="simulation") as (socket, ready):
            for _ in range(4):
                socket.send_bytes(png())
                last = socket.receive_json()
    finally:
        live_tracking.log.removeHandler(handler)
    line = next(r for r in records if r.startswith("tracking_session_closed"))
    audit = json.loads(line.split(" ", 1)[1])
    assert audit["session_id"] == ready["session_id"] and audit["chain_head"] == last["trace"]["chain"] and audit["frames_processed"] == 4 and audit["source_declared"] == "simulation"
    assert "create" not in line and "token" not in line.lower() and "png" not in line.lower()


# ----------------------------------------------------------------------------- L15C.4B: revocation window, session records, asynchronous analysis
def api_with(detector, vision=None, verifier=None):
    settings = Settings()
    vision = vision or Vision(settings, SimpleNamespace(ready=True, catalogue=lambda: []))
    return create_app(settings, vision=vision, verifier=verifier or Verifier(), detector=detector)


def test_token_must_be_renewed_in_time_or_the_stream_is_cut(monkeypatch):
    monkeypatch.setattr(live_tracking, "REAUTH_MAX_S", 1.2)
    monkeypatch.setattr(live_tracking, "REAUTH_HINT_S", 0.3)
    with TestClient(app(Detector(moving())), base_url="http://localhost") as client, session(client) as (socket, ready):
        assert ready["reauth"]["max_s"] == 1.2
        time.sleep(0.5)  # past the hint point: the next message is preceded by a renewal request
        socket.send_bytes(png())
        assert socket.receive_json()["status"] == "reauth_requested"
        assert socket.receive_json()["status"] == "tracking"
        socket.send_text(json.dumps({"action": "refresh", "token": jwt_like(iat=time.time() + 1)}))  # strictly newer than the handshake token
        assert socket.receive_json() == {"status": "reauth_ok", "deadline_s": 1.2}
        time.sleep(0.8)  # beyond the ORIGINAL deadline: still served, because the token was renewed (and asked to renew again)
        socket.send_bytes(png())
        replies = [socket.receive_json(), socket.receive_json()]
        assert [r["status"] for r in replies] == ["reauth_requested", "tracking"]
        time.sleep(1.4)  # no renewal: fail closed on the next frame
        socket.send_bytes(png())
        with pytest.raises(WebSocketDisconnect) as denied:
            socket.receive_json()
        assert denied.value.code == 4401


def test_a_silent_client_is_cut_at_its_renewal_deadline(monkeypatch):
    monkeypatch.setattr(live_tracking, "REAUTH_MAX_S", 0.6)
    with TestClient(app(Detector(moving())), base_url="http://localhost") as client, session(client) as (socket, _), pytest.raises(WebSocketDisconnect) as denied:
        socket.receive_json()
    assert denied.value.code == 4401


def test_renewal_with_a_stale_or_foreign_token_does_not_extend_the_deadline():
    with TestClient(app(Detector(moving())), base_url="http://localhost") as client:
        with session(client) as (socket, _):
            socket.send_text(json.dumps({"action": "refresh", "token": jwt_like(age=600)}))  # valid signature but issued 10 minutes ago
            assert socket.receive_json() == {"status": "error", "code": "stale_token"}
            socket.send_bytes(png())
            assert socket.receive_json()["status"] == "tracking"  # the session survives, with its ORIGINAL deadline
        with session(client) as (socket, _):
            socket.send_text(json.dumps({"action": "refresh", "token": jwt_like(iat=time.time() - 500)}))  # an OLD token recycled: not newer than the current one
            assert socket.receive_json() == {"status": "error", "code": "stale_token"}
        with session(client) as (socket, _):
            socket.send_text(json.dumps({"action": "refresh", "token": jwt_like("create2", iat=time.time() + 5)}))  # another user's token
            with pytest.raises(WebSocketDisconnect) as denied:
                socket.receive_json()
            assert denied.value.code == 4403
        with session(client) as (socket, _):
            socket.send_text(json.dumps({"action": "refresh", "token": jwt_like("bad")}))
            with pytest.raises(WebSocketDisconnect) as denied:
                socket.receive_json()
            assert denied.value.code == 4401


def test_closed_sessions_leave_a_canonical_record_readable_by_a_service_only():
    application = api_with(Detector(moving()))
    with TestClient(application, base_url="http://localhost") as client:
        with session(client, source="webcam") as (socket, ready):
            for _ in range(12):
                socket.send_bytes(png())
                socket.receive_json()
            socket.send_text(json.dumps({"action": "end"}))
            socket.receive_json()
        sid = ready["session_id"]
        auth = lambda name: {"Authorization": f"Bearer {jwt_like(name)}"}  # noqa: E731
        assert client.get(f"/v1/video-sessions/{sid}").status_code == 401
        assert client.get(f"/v1/video-sessions/{sid}", headers=auth("create")).status_code == 403  # a human token never reads the registry
        assert client.get(f"/v1/video-sessions/{sid}", headers=auth("read")).status_code == 403
        assert client.get("/v1/video-sessions/0000000000000000", headers=auth("service")).status_code == 404
        assert client.get("/v1/video-sessions/not-a-session", headers=auth("service")).status_code == 422
        record = client.get(f"/v1/video-sessions/{sid}", headers=auth("service")).json()
    body = {k: v for k, v in record.items() if k != "record_sha256"}
    assert hashlib.sha256(live_tracking.canonical(body).encode()).hexdigest() == record["record_sha256"]
    assert record["owner"] == "user-1" and record["origin"] == "physical_unverified" and record["end_reason"] == "client_end" and record["conformity_claimed"] is False
    assert record["provenance"]["images_kept"] is False and record["provenance"]["detector_sha256"] == "a" * 64 and record["counts"]["unique_tracks_confirmed"] == 1
    assert [t["id"] for t in record["tracks"]] == [1] and record["tracks"][0]["route_reason"] == "no_anomaly_model" and record["abstentions"] == {"no_anomaly_model": 1}
    assert [e["type"] for e in record["events"]] == ["enter"] and record["frames_processed"] == 12


def test_an_abrupt_disconnect_still_leaves_a_record():
    with TestClient(app(Detector(moving())), base_url="http://localhost") as client:
        with session(client, source="simulation") as (socket, ready):
            for _ in range(5):
                socket.send_bytes(png())
                socket.receive_json()
        time.sleep(0.5)
        record = live_tracking.REGISTRY.get(ready["session_id"])
    assert record["end_reason"] == "disconnect" and record["origin"] == "simulation" and record["frames_processed"] == 5


class StubVision:
    def __init__(self, qualification="experimental_candidate", fail=False):
        self.calls, self.qualification, self.fail = [], qualification, fail
        self.models = SimpleNamespace(ready=True)

    def catalogue(self):
        return [{"product": "metal_nut", "qualification": self.qualification, "available": True}]

    def analyze(self, product, data, visuals):
        self.calls.append(product)
        if self.fail:
            raise RuntimeError("model crashed")
        return {"decision": "experimental_no_anomaly", "raw_score": 0.5, "image_threshold": 1.0, "qualification": self.qualification, "model_version": "v" * 64, "registry_version": 3}


def one_nut(n=40):
    return [[Detection("Nut", 0.9, (100.0, 100.0, 400.0, 400.0))]] * n


def run_analysis(vision, handshake, script, frames=14):
    with TestClient(api_with(Detector(script), vision), base_url="http://localhost") as client, session(client, **handshake) as (socket, _):
        last = None
        for _ in range(frames):
            socket.send_bytes(png())
            last = socket.receive_json()
            time.sleep(0.05)
        socket.send_text(json.dumps({"action": "end"}))
        socket.receive_json()
    return last


def test_analysis_runs_once_per_track_asynchronously_and_never_claims_conformity():
    vision = StubVision()
    last = run_analysis(vision, {"declared_product": "metal_nut", "analyze": True}, one_nut())
    track = last["tracks"][0]
    assert vision.calls == ["metal_nut"]  # 14 frames, ONE analysis for the track
    assert track["analysis"]["status"] == "done" and track["analysis"]["conformity_claimed"] is False and track["outcome"] == "no_anomaly_signal_experimental"
    assert track["analysis"]["qualification"] == "experimental_candidate" and last["conformity_claimed"] is False


def test_analysis_is_refused_for_unqualified_models_undeclared_products_and_when_not_requested():
    vision = StubVision(qualification="predictive_no_go")
    last = run_analysis(vision, {"declared_product": "metal_nut", "analyze": True}, one_nut())
    assert vision.calls == [] and last["tracks"][0]["route"]["reason"] == "model_not_qualified" and last["tracks"][0]["analysis"]["status"] == "not_requested"
    vision = StubVision()
    run_analysis(vision, {"declared_product": "metal_nut"}, one_nut())  # analysis not requested by the handshake
    run_analysis(vision, {}, one_nut())  # no declared product
    assert vision.calls == []


def test_analysis_waits_for_a_single_object_in_view_and_is_still_done_once():
    vision = StubVision()
    two = [Detection("Nut", 0.9, (100.0, 100.0, 400.0, 400.0)), Detection("Nut", 0.9, (420.0, 100.0, 620.0, 400.0))]
    last = run_analysis(vision, {"declared_product": "metal_nut", "analyze": True}, [two] * 6, frames=6)
    assert vision.calls == [] and {t["analysis"]["status"] for t in last["tracks"]} == {"waiting"}
    assert last["tracks"][0]["analysis"]["reason"] == "framing_mismatch_multiple_objects"
    vision = StubVision()
    run_analysis(vision, {"declared_product": "metal_nut", "analyze": True}, [two] * 5 + one_nut(12), frames=17)
    assert len(vision.calls) == 1


def test_a_failing_analysis_abstains_and_is_not_retried():
    vision = StubVision(fail=True)
    last = run_analysis(vision, {"declared_product": "metal_nut", "analyze": True}, one_nut())
    assert vision.calls == ["metal_nut"] and last["tracks"][0]["analysis"]["status"] == "failed" and last["tracks"][0]["outcome"] == "abstained"


# ----------------------------------------------------------------------------- L15C.4C: durable spool and owner-scoped listing
def make_record(sid, owner="user-1", ended="2026-12-27T20:00:00+00:00"):
    body = {"session_id": sid, "owner": owner, "ended_at": ended, "origin": "simulation", "end_reason": "disconnect", "frames_processed": 3, "counts": {"unique_tracks_confirmed": 1}}
    return {**body, "record_sha256": hashlib.sha256(live_tracking.canonical(body).encode()).hexdigest()}


def test_spool_survives_a_restart_ignores_tampered_files_and_expires(tmp_path, monkeypatch):
    first = live_tracking.SessionRegistry()
    first.configure(tmp_path)
    first.put(make_record("a" * 16))
    restarted = live_tracking.SessionRegistry()  # a new process: empty memory, same spool
    restarted.configure(tmp_path)
    assert restarted.get("a" * 16)["owner"] == "user-1"
    (tmp_path / ("b" * 16 + ".json")).write_text(json.dumps({**make_record("b" * 16), "frames_processed": 999}), encoding="utf-8")  # does not hash to itself
    assert restarted.get("b" * 16) is None
    (tmp_path / ("c" * 16 + ".json")).write_text("not json", encoding="utf-8")
    assert restarted.get("c" * 16) is None and restarted.get("d" * 16) is None
    monkeypatch.setattr(live_tracking, "SPOOL_TTL_S", -1.0)
    assert live_tracking.SessionRegistry().get("a" * 16) is None  # expired (and never even loaded without configure)
    late = live_tracking.SessionRegistry()
    late.configure(tmp_path)
    assert late.get("a" * 16) is None


def test_spool_is_bounded_and_listing_is_scoped_to_one_owner(tmp_path, monkeypatch):
    monkeypatch.setattr(live_tracking, "SPOOL_MAX_FILES", 3)
    registry = live_tracking.SessionRegistry()
    registry.configure(tmp_path)
    for i, owner in enumerate(("user-1", "user-2", "user-1", "user-1", "user-2")):
        registry.put(make_record(f"{i:016x}", owner, ended=f"2026-12-27T20:0{i}:00+00:00"))
        time.sleep(0.02)
    assert len(list(tmp_path.glob("*.json"))) == 3
    fresh = live_tracking.SessionRegistry()
    fresh.configure(tmp_path)
    mine = fresh.for_owner("user-1")
    assert [r["session_id"] for r in mine] == [f"{3:016x}", f"{2:016x}"] and all("tracks" not in r for r in mine)  # newest first, no content, nobody else's
    assert [r["session_id"] for r in fresh.for_owner("user-2")] == [f"{4:016x}"]
    assert fresh.for_owner("nobody") == []


def test_owner_listing_route_is_for_a_service_only(tmp_path):
    settings = Settings(spool_dir=tmp_path)
    vision = Vision(settings, SimpleNamespace(ready=True, catalogue=lambda: []))
    with TestClient(create_app(settings, vision=vision, verifier=Verifier(), detector=Detector(moving())), base_url="http://localhost") as client:
        owner = "11111111-1111-4111-8111-111111111111"
        live_tracking.REGISTRY.put(make_record("e" * 16, owner))  # the registry is configured with the spool by create_app
        auth = lambda name: {"Authorization": f"Bearer {jwt_like(name)}"}  # noqa: E731
        assert client.get(f"/v1/video-sessions?owner={owner}").status_code == 401
        assert client.get(f"/v1/video-sessions?owner={owner}", headers=auth("create")).status_code == 403
        assert client.get("/v1/video-sessions?owner=not-an-owner", headers=auth("service")).status_code == 422
        rows = client.get(f"/v1/video-sessions?owner={owner}", headers=auth("service")).json()
        assert [r["session_id"] for r in rows] == ["e" * 16] and client.get("/v1/video-sessions?owner=" + "2" * 8 + "-2222-4222-8222-222222222222", headers=auth("service")).json() == []
    assert (tmp_path / ("e" * 16 + ".json")).exists()  # the closed record reached the durable spool
    live_tracking.REGISTRY.configure(None)


# ----------------------------------------------------------------------------- DEP.3A T5: revocation bound under 10 s
def test_default_revocation_bound_is_under_ten_seconds():
    assert live_tracking.REFRESH_MAX_AGE_S + live_tracking.REAUTH_MAX_S < live_tracking.REVOCATION_BOUND_S == 10.0
    assert live_tracking.REAUTH_HINT_S < live_tracking.REAUTH_MAX_S


@pytest.mark.parametrize("name,value", [("MS02_REAUTH_MAX_S", "abc"), ("MS02_REAUTH_MAX_S", "0.01"), ("MS02_REAUTH_MAX_S", "9999")])
def test_reauth_settings_are_validated(monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    with pytest.raises(RuntimeError):
        live_tracking._seconds(name, 6.0)


def test_unavailable_ms07_means_no_fresh_token_and_the_stream_is_cut_within_the_bound(monkeypatch):
    monkeypatch.setattr(live_tracking, "REAUTH_MAX_S", 0.8)
    monkeypatch.setattr(live_tracking, "REAUTH_HINT_S", 0.3)
    with TestClient(app(Detector(moving())), base_url="http://localhost") as client, session(client) as (socket, _):
        started = time.monotonic()
        with pytest.raises(WebSocketDisconnect) as denied:
            socket.receive_json()  # the client never obtains a renewal (MS07 down or session revoked): fail closed
        assert denied.value.code == 4401
        assert time.monotonic() - started < live_tracking.REVOCATION_BOUND_S


def test_replaying_the_current_token_does_not_extend_the_deadline():
    with TestClient(app(Detector(moving())), base_url="http://localhost") as client, session(client) as (socket, _):
        replay = jwt_like(iat=time.time() - 1)
        socket.send_text(json.dumps({"action": "refresh", "token": replay}))
        assert socket.receive_json() == {"status": "error", "code": "stale_token"}
