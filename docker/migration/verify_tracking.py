# ruff: noqa: E501
"""L15C.4 - the video tracking WebSocket through the REAL gateway, TLS (CA-validated), JWT and MS02 of an ISOLATED stack.

  VQ360_IMAGE_TAG=net9 VQ360_ENABLE_DETECTOR=1 python docker/net4/net4.py run docker/migration/verify_tracking.py

Frames come from the SIMULATION tracking pack (synthetic belt motion of authorised dataset photos): nothing here is a physical capture. Passwords are read
from mounted files and never printed. Results are written to /out/tracking-http.json.
"""
import hashlib
import json
import os
import ssl
import statistics
import sys
import time
from pathlib import Path

from websockets.exceptions import ConnectionClosed, InvalidStatus
from websockets.sync.client import connect

sys.path.insert(0, "/g")
from gw import CONTEXT, call, login  # noqa: E402

URL = "wss://127.0.0.1:8443/ms02/v1/live/tracking"
ORIGIN = {"Origin": os.environ.get("VQ_ORIGIN", "https://127.0.0.1:9643")}  # the portal origin MS02 accepts for live streams (isolated 9643, main 9543)
PACK = Path("/ds/external/_simulation/tracking_pack")
RESULTS = {}


def journey(name):
    def wrap(function):
        try:
            RESULTS[name] = {"pass": True, "detail": function()}
        except Exception as error:  # noqa: BLE001 - report, never raise
            RESULTS[name] = {"pass": False, "detail": f"{type(error).__name__}: {error}"[:600]}
        return function

    return wrap


frames = [(PACK / f"TRK-{i:04d}.png").read_bytes() for i in range(2, 90)]
manifest = json.loads((PACK / "simulation_pack.json").read_text())
assert manifest["simulation"] is True
ssl_context: ssl.SSLContext = CONTEXT


def open_ws(token, headers=ORIGIN, **handshake):
    ws = connect(URL, ssl=ssl_context, additional_headers=headers, open_timeout=15, close_timeout=5, max_size=2**22)
    ws.send(json.dumps({"token": token, **handshake}) if token is not None else "{}")
    return ws


def close_code_after_handshake(token, **handshake):
    try:
        ws = open_ws(token, **handshake)
    except InvalidStatus as error:
        return f"http_{error.response.status_code}"
    try:
        ws.recv(timeout=10)
        return "no_close"
    except ConnectionClosed as closed:
        return closed.rcvd.code if closed.rcvd else "closed_without_code"


@journey("tls_validated_and_auth_and_rbac")
def _():
    tokens = {"operator": login("operator", "ms02"), "viewer": login("viewer", "ms02")}
    out = {
        "empty_handshake": close_code_after_handshake(None),
        "garbage_token": close_code_after_handshake("not.a.jwt"),
        "viewer_read_only": close_code_after_handshake(tokens["viewer"]),
        "invalid_source": close_code_after_handshake(tokens["operator"], source="webcam; DROP"),
        "invalid_declared_product": close_code_after_handshake(tokens["operator"], declared_product="../etc"),
        "invalid_line": close_code_after_handshake(tokens["operator"], line={"axis": "z", "fraction": 0.5}),
    }
    try:
        connect(URL, ssl=ssl_context, additional_headers={"Origin": "https://evil.example"}, open_timeout=10)
        out["foreign_origin"] = "accepted"
    except InvalidStatus as error:
        out["foreign_origin"] = f"http_{error.response.status_code}"
    except ConnectionClosed as closed:
        out["foreign_origin"] = closed.rcvd.code if closed.rcvd else "closed"
    assert out["empty_handshake"] == 1003 and out["garbage_token"] == 4401 and out["viewer_read_only"] == 4403, out
    assert out["invalid_source"] == 1003 and out["invalid_declared_product"] == 1003 and out["invalid_line"] == 1003, out
    assert out["foreign_origin"] in ("http_403", 4403), out
    globals()["TOKEN"] = tokens["operator"]
    return out


def session(**handshake):
    time.sleep(0.8)  # let the gateway and MS02 release the stream of the previous connection (3 concurrent streams at most)
    ws = open_ws(globals()["TOKEN"], **handshake)
    ready = json.loads(ws.recv(timeout=15))
    assert ready["status"] == "ready", ready
    return ws, ready


@journey("tracking_session_trace_and_summary")
def _():
    ws, ready = session(source="simulation", line={"axis": "x", "fraction": 0.5})
    chain = hashlib.sha256(f"vq360-tracking-session:{ready['session_id']}".encode()).hexdigest()
    replies = []
    for i, data in enumerate(frames[:30], 1):
        ws.send(data)
        r = json.loads(ws.recv(timeout=30))
        assert r["status"] == "tracking" and r["conformity_claimed"] is False and r["scope"] == "experimental_not_qualified", r
        digest = json.dumps([[t["id"], t["label"], [round(v, 1) for v in t["bbox_xyxy"]], t["outcome"]] for t in r["tracks"]], separators=(",", ":"))
        chain = hashlib.sha256(f"{chain}|{i}|{hashlib.sha256(data).hexdigest()}|{digest}".encode()).hexdigest()
        assert r["trace"] == {"frame_sha256": hashlib.sha256(data).hexdigest(), "chain": chain}, f"frame {i}"
        assert all(t["outcome"] in ("abstained", "eligible_not_run_in_stream") for t in r["tracks"])
        replies.append(r)
    ws.send(json.dumps({"action": "end"}))
    summary = json.loads(ws.recv(timeout=15))
    ws.close()
    assert summary["status"] == "summary" and summary["chain_head"] == chain and summary["frames_processed"] == 30 and summary["conformity_claimed"] is False
    return {"frames": 30, "unique_tracks_confirmed": summary["counts"]["unique_tracks_confirmed"], "by_class": summary["counts"]["by_class_at_confirmation"], "exits": summary["counts"]["exits"], "line_crossings": summary["counts"]["line_crossings"],
            "chain_recomputed_client_side": True, "routes_seen": sorted({t["route"]["reason"] for r in replies for t in r["tracks"]}), "detector": ready["detector"], "tracker": ready["tracker"]["name"] + "/" + ready["tracker"]["version"], "source_declared": summary["source_declared"]}


@journey("session_isolation")
def _():
    a, ra = session()
    b, rb = session()
    try:
        for data in frames[10:22]:
            a.send(data)
            last_a = json.loads(a.recv(timeout=30))
        b.send(frames[20])
        first_b = json.loads(b.recv(timeout=30))
    finally:
        a.close()
        b.close()
    assert ra["session_id"] != rb["session_id"] and first_b["frame_index"] == 1 and first_b["counts"]["unique_tracks_confirmed"] == 0 and last_a["frame_index"] == 12, (first_b, last_a)
    return {"sessions_distinct": True, "second_session_frame_index": first_b["frame_index"], "second_session_unique": first_b["counts"]["unique_tracks_confirmed"], "first_session_unique": last_a["counts"]["unique_tracks_confirmed"]}


@journey("overload_stale_frame_shedding_and_stream_cap")
def _():
    time.sleep(2)  # let the server release the streams of the previous journeys
    ws, _ = session()
    try:
        for data in frames[:6]:  # 6 frames back to back: only the newest one waiting behind the busy detector is analysed, the stale ones are dropped and reported
            ws.send(data)
        replies = []
        deadline = time.time() + 30
        while time.time() < deadline and not (replies and replies[-1]["status"] == "tracking" and len(replies) >= 2 and sum(r["status"] == "tracking" for r in replies) >= 2):
            replies.append(json.loads(ws.recv(timeout=10)))
    finally:
        ws.close()
    statuses = [r["status"] for r in replies]
    time.sleep(1.5)
    opened = []
    try:
        for _ in range(3):
            opened.append(session()[0])
        fourth = close_code_after_handshake(globals()["TOKEN"])  # the 4th concurrent stream (3 are open) is refused
    finally:
        for w in opened:
            w.close()
    assert statuses[0] == "tracking" and statuses.count("dropped") >= 3 and statuses[-1] == "tracking", statuses
    assert all(r.get("reason") == "stale_frame" for r in replies if r["status"] == "dropped")
    assert fourth == 4403 or str(fourth).startswith("http_"), fourth
    return {"statuses_of_6_burst_frames": statuses, "dropped": statuses.count("dropped"), "analysed": statuses.count("tracking"), "fourth_concurrent_stream": fourth}


@journey("latency_and_throughput_sequential")
def _():
    ws, _ = session(source="simulation")
    trips, server_ms, detect_ms = [], [], []
    started = time.perf_counter()
    for data in frames[:60]:
        t0 = time.perf_counter()
        ws.send(data)
        r = json.loads(ws.recv(timeout=30))
        if r["status"] == "tracking":
            trips.append((time.perf_counter() - t0) * 1000)
            server_ms.append(r["timing_ms"]["total"])
            detect_ms.append(r["timing_ms"]["detect"])
    elapsed = time.perf_counter() - started
    ws.close()
    q = lambda v, p: round(sorted(v)[min(len(v) - 1, max(0, int(len(v) * p + 0.9999) - 1))], 1)  # noqa: E731
    return {"frames": len(trips), "frames_sent": 60, "fps": round(len(trips) / elapsed, 2), "round_trip_ms": {"p50": q(trips, 0.5), "p95": q(trips, 0.95), "p99": q(trips, 0.99)}, "server_total_ms_median": round(statistics.median(server_ms), 1), "server_detect_ms_median": round(statistics.median(detect_ms), 1)}


@journey("existing_endpoints_unchanged")
def _():
    token = globals()["TOKEN"]
    models = call("GET", "/ms02/v1/models", token=token)
    image = frames[0]
    detections = call("POST", "/ms02/v1/detections", raw=image, token=token, headers={"Content-Type": "image/png"})
    anonymous = call("POST", "/ms02/v1/detections", raw=image, headers={"Content-Type": "image/png"})
    assert models[0] == 200 and detections[0] == 200 and anonymous[0] == 401, (models[0], detections[0], anonymous[0])
    return {"models": models[0], "detections": detections[0], "anonymous": anonymous[0], "models_listed": [m["product"] + ":" + m["qualification"] for m in models[1]]}


Path("/out").mkdir(exist_ok=True)
Path("/out/tracking-http.json").write_text(json.dumps({"simulation": True, "physical_validation": False, "results": RESULTS}, indent=1))
print(json.dumps({k: {"pass": v["pass"], "detail": v["detail"]} for k, v in RESULTS.items()}, indent=1)[:6000])
sys.exit(0 if all(v["pass"] for v in RESULTS.values()) else 1)
