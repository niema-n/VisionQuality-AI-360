# ruff: noqa: E501
"""L15C.4C - persistence and RECOVERY across restarts of MS01 and MS02 (two phases), through the real gateway, JWT and MS07.

  qualify_main.py docker/migration/verify_video_restart.py before     # Y persisted; X closed normally but not persisted; Z cut abruptly (browser closed)
  docker restart <ms01> <ms02>
  qualify_main.py docker/migration/verify_video_restart.py after      # Y intact; X and Z recovered from MS02's durable spool through MS01; no forgery possible

SIMULATION frames; passwords from mounted files, never printed.
"""
import json
import os
import ssl
import sys
from pathlib import Path

from websockets.sync.client import connect

sys.path.insert(0, "/g")
from gw import CONTEXT, SECRETS, call  # noqa: E402

URL = "wss://127.0.0.1:8443/ms02/v1/live/tracking"
ORIGIN = {"Origin": os.environ.get("VQ_ORIGIN", "https://127.0.0.1:9643")}
PACK = Path("/ds/external/_simulation/tracking_pack")
frames = [(PACK / f"TRK-{i:04d}.png").read_bytes() for i in range(2, 30)]
ssl_context: ssl.SSLContext = CONTEXT
phase = sys.argv[1]


def login(user, audience):
    password = (SECRETS / f"vq-{user}-password").read_text().strip()
    return call("POST", "/ms07/v1/auth/login", {"username": f"vq-{user}", "password": password, "audience": f"vq360-{audience}"})[1]["access_token"]


def stream(token, n=15, end=True):
    ws = connect(URL, ssl=ssl_context, additional_headers=ORIGIN, open_timeout=15, close_timeout=5, max_size=2**22)
    ws.send(json.dumps({"token": token, "source": "simulation"}))
    sid = json.loads(ws.recv(timeout=15))["session_id"]
    for data in frames[:n]:
        ws.send(data)
        ws.recv(timeout=30)
    if end:
        ws.send(json.dumps({"action": "end"}))
        ws.recv(timeout=15)
        ws.close()
    else:
        ws.socket.close()  # the browser tab is closed / the network drops: no `end`, no close handshake
    return sid


out = {}
t02, t01, viewer01 = login("operator", "ms02"), login("operator", "ms01"), login("viewer", "ms01")
if phase == "before":
    y, x, z = stream(t02), stream(t02), stream(t02, end=False)
    created = call("POST", "/ms01/v1/video-sessions", {"session_id": y}, token=t01)
    assert created[0] == 201, created[0]
    out = {"persisted": y, "closed_unpersisted": x, "cut_unpersisted": z, "sha": created[1]["record_sha256"], "persisted_at": created[1]["persisted_at"]}
    Path("/out/restart-ids.json").write_text(json.dumps(out))
else:
    ids = json.loads(Path("/out/restart-ids.json").read_text())
    detail = call("GET", f"/ms01/v1/video-sessions/{ids['persisted']}", token=t01)
    listing = call("GET", "/ms01/v1/video-sessions/recoverable", token=t01)
    found = {r["session_id"]: r for r in listing[1]} if listing[0] == 200 else {}
    foreign = call("GET", "/ms01/v1/video-sessions/recoverable", token=viewer01)  # read-only account: not allowed to recover anything
    anonymous = call("GET", "/ms01/v1/video-sessions/recoverable")
    forged_body = call("POST", "/ms01/v1/video-sessions/recover", {"session_id": "0123456789abcdef", "owner": "00000000-0000-4000-8000-000000000000"}, token=t01)  # a body is ignored: MS01 uses the token's own subject
    again = call("POST", "/ms01/v1/video-sessions/recover", token=t01)
    stored = {m["session_id"]: m for m in call("GET", "/ms01/v1/video-sessions", token=t01)[1]}
    x_detail = call("GET", f"/ms01/v1/video-sessions/{ids['closed_unpersisted']}", token=t01)
    z_detail = call("GET", f"/ms01/v1/video-sessions/{ids['cut_unpersisted']}", token=t01)
    others = call("GET", f"/ms01/v1/video-sessions/{ids['closed_unpersisted']}", token=viewer01)
    replay = call("POST", "/ms01/v1/video-sessions", {"session_id": ids["persisted"]}, token=t01)
    out = {"persisted_after_restart": detail[0], "same_sha": detail[1].get("record_sha256") == ids["sha"], "same_persisted_at": detail[1].get("persisted_at") == ids["persisted_at"],
           "recoverable_after_ms02_restart": sorted(found), "recoverable_has_X_and_Z": {ids["closed_unpersisted"], ids["cut_unpersisted"]} <= set(found), "persisted_one_not_offered": ids["persisted"] not in found,
           "viewer_recoverable": foreign[0], "anonymous_recoverable": anonymous[0], "forged_body_recover": forged_body[0], "recovered_by_first_recover": sorted(forged_body[1].get("recovered", [])), "second_recover_recovered": again[1].get("recovered"),
           "X_end_reason": x_detail[1].get("end_reason"), "Z_end_reason": z_detail[1].get("end_reason"), "X_stored": x_detail[0], "Z_stored": z_detail[0], "other_user_detail": others[0], "replay_persisted": replay[0],
           "all_three_stored": {ids["persisted"], ids["closed_unpersisted"], ids["cut_unpersisted"]} <= set(stored)}
    assert detail[0] == 200 and out["same_sha"] and out["same_persisted_at"] and out["recoverable_has_X_and_Z"] and out["persisted_one_not_offered"], out
    assert foreign[0] == 403 and anonymous[0] == 401 and forged_body[0] == 200 and again[1].get("recovered") == [] and out["all_three_stored"], out
    assert out["X_end_reason"] == "client_end" and out["Z_end_reason"] == "disconnect" and others[0] == 404 and replay[0] == 200, out
Path("/out/video-restart-" + phase + ".json").write_text(json.dumps(out, indent=1))
print(json.dumps(out, indent=1))
