# ruff: noqa: E501
"""L15C.4B - video sessions persisted in MS01 and the bounded revocation window, through the REAL gateway (TLS validated), JWT and MS07 of an ISOLATED stack.

  VQ360_IMAGE_TAG=net9 VQ360_ENABLE_DETECTOR=1 python docker/net4/net4.py run docker/migration/verify_video.py

SIMULATION frames (synthetic belt motion of authorised dataset photos): nothing is a physical capture. Passwords are read from mounted files, never printed.
Results: /out/video-http.json. The revocation journey waits for the server to cut the stream (about 90 s): it MEASURES the window.
"""
import base64
import json
import os
import ssl
import sys
import time
from pathlib import Path

from websockets.exceptions import ConnectionClosed, InvalidMessage
from websockets.sync.client import connect

sys.path.insert(0, "/g")
from gw import CONTEXT, SECRETS, call  # noqa: E402

URL = "wss://127.0.0.1:8443/ms02/v1/live/tracking"
ORIGIN = {"Origin": os.environ.get("VQ_ORIGIN", "https://127.0.0.1:9643")}  # the portal origin MS02 accepts for live streams (isolated 9643, main 9543)
PACK = Path("/ds/external/_simulation/tracking_pack")
RESULTS = {}
frames = [(PACK / f"TRK-{i:04d}.png").read_bytes() for i in range(2, 60)]
ssl_context: ssl.SSLContext = CONTEXT


def journey(name):
    def wrap(function):
        try:
            RESULTS[name] = {"pass": True, "detail": function()}
        except Exception as error:  # noqa: BLE001 - report, never raise
            RESULTS[name] = {"pass": False, "detail": f"{type(error).__name__}: {error}"[:700]}
        return function

    return wrap


def login_pair(user, audience):
    password = (SECRETS / f"vq-{user}-password").read_text().strip()
    status, pair, _ = call("POST", "/ms07/v1/auth/login", {"username": f"vq-{user}", "password": password, "audience": f"vq360-{audience}"})
    assert status == 200, f"login {user}/{audience} -> {status}"
    return pair


def claims(token):
    payload = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))


def open_stream():
    for attempt in range(4):  # the gateway and MS02 release the previous stream a moment after it closes (3 concurrent streams at most)
        time.sleep(1.0 + attempt)
        try:
            return connect(URL, ssl=ssl_context, additional_headers=ORIGIN, open_timeout=15, close_timeout=5, max_size=2**22)
        except (InvalidMessage, OSError):
            continue
    raise AssertionError("the stream could not be opened")


def run_stream(token, n=25, **handshake):
    ws = open_stream()
    ws.send(json.dumps({"token": token, **handshake}))
    ready = json.loads(ws.recv(timeout=15))
    assert ready["status"] == "ready", ready
    for data in frames[:n]:
        ws.send(data)
        reply = json.loads(ws.recv(timeout=30))
        assert reply["status"] in ("tracking", "dropped"), reply
    ws.send(json.dumps({"action": "end"}))
    summary = json.loads(ws.recv(timeout=15))
    ws.close()
    return ready["session_id"], summary


def persist(token, session):
    return call("POST", "/ms01/v1/video-sessions", {"session_id": session}, token=token)


STATE = {}


@journey("persist_idempotent_isolated_and_gateway_scope")
def _():
    pair02, pair01 = login_pair("operator", "ms02"), login_pair("operator", "ms01")
    STATE["operator_ms01"] = pair01["access_token"]
    sid, summary = run_stream(pair02["access_token"], source="simulation")
    STATE["sid"] = sid
    first = persist(pair01["access_token"], sid)
    replay = persist(pair01["access_token"], sid)
    assert first[0] == 201 and replay[0] == 200, (first[0], replay[0])
    record, again = first[1], replay[1]
    assert record["record_sha256"] == again["record_sha256"] and record["persisted_at"] == again["persisted_at"]
    assert record["origin"] == "simulation" and record["conformity_claimed"] is False and record["provenance"]["images_kept"] is False and record["chain_head"] == summary["chain_head"], record
    assert record["frames_processed"] == 25 and record["end_reason"] == "client_end" and record["fetched_from"] == "ms02-vision"
    # the declared source decides the origin: a video file is "physical_unverified" (a label by the client, NOT a proof), kept apart from simulation for MS05
    vsid, _ = run_stream(pair02["access_token"], n=12, source="video_file")
    video_file = persist(pair01["access_token"], vsid)
    assert video_file[0] == 201 and video_file[1]["origin"] == "physical_unverified" and video_file[1]["conformity_claimed"] is False, video_file[:1]
    STATE["video_file_session"] = vsid
    # isolation and roles
    viewer = login_pair("viewer", "ms01")["access_token"]
    quality = login_pair("quality", "ms01")["access_token"]
    mine = call("GET", "/ms01/v1/video-sessions", token=pair01["access_token"])
    others = call("GET", "/ms01/v1/video-sessions", token=viewer)
    detail = call("GET", f"/ms01/v1/video-sessions/{sid}", token=pair01["access_token"])
    foreign = call("GET", f"/ms01/v1/video-sessions/{sid}", token=viewer)
    reviewer = call("GET", f"/ms01/v1/video-sessions/{sid}", token=quality)
    forged = persist(pair01["access_token"], "0123456789abcdef")  # a session id MS02 never produced
    viewer_post = persist(viewer, sid)
    invalid = call("POST", "/ms01/v1/video-sessions", {"session_id": "../x"}, token=pair01["access_token"])
    anonymous = call("POST", "/ms01/v1/video-sessions", {"session_id": sid})
    gateway_registry = call("GET", f"/ms02/v1/video-sessions/{sid}", token=pair02["access_token"])
    assert mine[0] == 200 and any(m["session_id"] == sid for m in mine[1]) and "tracks" not in mine[1][0]
    assert others[0] == 200 and others[1] == [] and foreign[0] == 404 and reviewer[0] == 200
    assert detail[0] == 200 and len(detail[1]["tracks"]) >= 1 and detail[1]["events"] is not None
    assert forged[0] == 404 and viewer_post[0] == 403 and invalid[0] == 422 and anonymous[0] == 401
    assert gateway_registry[0] in (404, 403), gateway_registry[0]  # MS02's registry is internal: not routed by the gateway
    return {"first": 201, "replay": 200, "tracks": detail[1]["unique_tracks"], "abstentions": detail[1]["abstentions"], "operator_list": len(mine[1]), "viewer_list": len(others[1]), "viewer_detail": foreign[0], "reviewer_detail": reviewer[0],
            "forged_session": forged[0], "viewer_post": viewer_post[0], "invalid_id": invalid[0], "anonymous": anonymous[0], "video_file_origin": video_file[1]["origin"], "ms02_registry_via_gateway": gateway_registry[0], "chain_head": record["chain_head"][:16]}


@journey("revocation_window_is_bounded_and_fail_closed")
def _():
    pair07, pair02, pair01 = login_pair("operator", "ms07"), login_pair("operator", "ms02"), login_pair("operator", "ms01")
    ws = open_stream()
    ws.send(json.dumps({"token": pair02["access_token"], "source": "simulation"}))
    ready = json.loads(ws.recv(timeout=15))
    assert ready["status"] == "ready"
    window = ready["reauth"]["max_s"]
    for data in frames[:3]:
        ws.send(data)
        assert json.loads(ws.recv(timeout=30))["status"] == "tracking"
    headers_07 = {"Authorization": "Bearer " + pair07["access_token"]}
    revoked_at = time.monotonic()
    sessions = [claims(p["access_token"]).get("sid") for p in (pair02, pair01)]
    for sid in sessions:
        call("DELETE", f"/ms07/v1/sessions/{sid}", headers=headers_07)
    call("POST", "/ms07/v1/auth/logout", headers=headers_07)
    refresh = call("POST", "/ms07/v1/auth/refresh", {"refresh_token": pair02["refresh_token"]})
    assert refresh[0] in (401, 403), f"MS07 minted a token for a revoked session ({refresh[0]})"
    ws.send(json.dumps({"action": "refresh", "token": pair02["access_token"]}))  # recycling the old token proves nothing: it is not NEWER
    recycled = json.loads(ws.recv(timeout=30))
    closed_code, frames_after = None, 0
    deadline = time.monotonic() + window + 40
    while time.monotonic() < deadline:
        try:
            ws.send(frames[frames_after % len(frames)])
            reply = json.loads(ws.recv(timeout=30))
            frames_after += 1 if reply.get("status") == "tracking" else 0
            time.sleep(1.0)
        except ConnectionClosed as closed:
            closed_code = closed.rcvd.code if closed.rcvd else "closed"
            break
    measured = time.monotonic() - revoked_at
    assert closed_code == 4401, f"the stream was not cut (code {closed_code})"
    assert measured <= window + 5, f"cut after {measured:.1f}s, window {window}s"
    late_persist = persist(pair01["access_token"], STATE.get("sid", "0" * 16))  # the revoked human session can no longer write either
    return {"mint_after_revocation": refresh[0], "recycled_token_reply": recycled, "stream_closed_with": closed_code, "seconds_from_revocation_to_cut": round(measured, 1), "configured_window_s": window,
            "frames_served_after_revocation": frames_after, "persist_with_revoked_session": late_persist[0]}


Path("/out").mkdir(exist_ok=True)
Path("/out/video-http.json").write_text(json.dumps({"simulation": True, "physical_validation": False, "results": RESULTS}, indent=1))
print(json.dumps(RESULTS, indent=1)[:6000])
sys.exit(0 if all(v["pass"] for v in RESULTS.values()) else 1)
