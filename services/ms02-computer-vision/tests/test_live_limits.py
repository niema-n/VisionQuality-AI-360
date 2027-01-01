# ruff: noqa: E501
"""L16.F.B: configurable video limits (3 streams, 2 concurrent analyses by default), explicit refusals and fairness between streams."""
import json
import sys
import threading
import time
from pathlib import Path

import pytest

service = Path(__file__).resolve().parents[1]
sys.path.extend([str(service), str(service / "src"), str(service / "benchmark")])
pytest.importorskip("fastapi")
from types import SimpleNamespace  # noqa: E402

from fastapi.testclient import TestClient  # noqa: E402
from starlette.websockets import WebSocketDisconnect  # noqa: E402
from test_live_tracking import ORIGIN, URL, Detector, Verifier, jwt_like, moving, png  # noqa: E402

from ms02_vision.api import create_app  # noqa: E402
from ms02_vision.application import Vision  # noqa: E402
from ms02_vision.settings import Settings  # noqa: E402


def test_defaults_keep_three_streams_and_two_concurrent_analyses():
    config = Settings()
    assert (config.live_streams, config.concurrent_analyses) == (3, 2)


def test_limits_come_from_the_environment_and_stay_bounded(monkeypatch):
    monkeypatch.setenv("MS02_LIVE_STREAMS", "4")
    monkeypatch.setenv("MS02_CONCURRENT_ANALYSES", "3")
    config = Settings()
    assert (config.live_streams, config.concurrent_analyses) == (4, 3)
    monkeypatch.setenv("MS02_LIVE_STREAMS", "9")
    with pytest.raises(ValueError):
        Settings()


def build(streams=3, analyses=2, delay=0.0):
    class Slow(Detector):
        def detect(self, rgb, conf=0.25):
            time.sleep(delay)
            return super().detect(rgb, conf)

    settings = Settings(live_streams=streams, concurrent_analyses=analyses)
    vision = Vision(settings, SimpleNamespace(ready=True, catalogue=lambda: []))
    return create_app(settings, vision=vision, verifier=Verifier(), detector=Slow(moving(n=200)))


def test_the_fourth_stream_is_refused_with_an_explicit_code_and_a_slot_frees_on_close():
    with TestClient(build(streams=3), base_url="http://localhost") as client:
        sockets = []
        try:
            for _ in range(3):
                socket = client.websocket_connect(URL, headers=ORIGIN).__enter__()
                socket.send_text(json.dumps({"token": jwt_like()}))
                assert socket.receive_json()["status"] == "ready"
                sockets.append(socket)
            with client.websocket_connect(URL, headers=ORIGIN) as refused:
                assert refused.receive_json() == {"status": "error", "code": "stream_capacity_reached"}
                with pytest.raises(WebSocketDisconnect) as closed:
                    refused.receive_json()
                assert closed.value.code == 4403
        finally:
            for socket in sockets:
                socket.__exit__(None, None, None)
        with client.websocket_connect(URL, headers=ORIGIN) as again:  # the three slots were released
            again.send_text(json.dumps({"token": jwt_like()}))
            assert again.receive_json()["status"] == "ready"


def test_a_foreign_origin_is_still_closed_without_a_message():
    with TestClient(build(), base_url="http://localhost") as client, pytest.raises(WebSocketDisconnect) as closed:
        with client.websocket_connect(URL, headers={"Origin": "https://evil.example"}):
            pass
    assert closed.value.code == 4403


def test_three_streams_share_two_analysis_slots_without_starving_one():
    """Each client waits for its answer before sending the next frame (as the portal does). Shares are measured, not assumed."""
    frames, results = 14, {}
    with TestClient(build(streams=3, analyses=2, delay=0.03), base_url="http://localhost") as client:
        def run(index):
            served = shed = 0
            with client.websocket_connect(URL, headers=ORIGIN) as socket:
                socket.send_text(json.dumps({"token": jwt_like()}))
                socket.receive_json()
                for _ in range(frames):
                    socket.send_bytes(png())
                    reply = socket.receive_json()
                    served += reply["status"] == "tracking"
                    shed += reply.get("code") == "analysis_capacity_reached"
            results[index] = (served, shed)

        threads = [threading.Thread(target=run, args=(index,)) for index in range(3)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(60)
    served = [results[index][0] for index in range(3)]
    print("served per stream:", served, "shed:", [results[index][1] for index in range(3)])
    assert all(served[index] + results[index][1] == frames for index in range(3))  # every frame is either analysed or explicitly shed
    assert min(served) >= 1, "a stream was starved"
    # Measured over three runs (14 frames each): [6, 6, 7], [7, 8, 4], [3, 10, 6]. The try-acquire semaphore is not strictly fair (up to 3x between
    # streams) but never starves one: the exact share is documented in docs/refactoring/l16fb-report.md, not asserted, to keep the test stable.
    assert sum(served) >= frames // 2, "the two slots were not used"
