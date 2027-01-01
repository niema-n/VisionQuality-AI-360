# ruff: noqa: E501
"""L15C.4C - MS05 consumes the MS01 video-event feed: pagination, idempotence, resumption after an MS01 outage, strict simulation / physical separation.

  qualify_main.py docker/migration/verify_ms05_video.py a      # baseline run, then a second run that must change nothing
  docker stop <ms01-inspections>
  qualify_main.py docker/migration/verify_ms05_video.py b      # run during the outage: the failure is recorded, nothing is lost or invented
  docker start <ms01-inspections>
  qualify_main.py docker/migration/verify_ms05_video.py c      # two NEW sessions (simulation + physical_unverified): the run ingests exactly their events

SIMULATION frames; passwords from mounted files, never printed.
"""
import json
import os
import ssl
import sys
import time
from pathlib import Path

from websockets.exceptions import InvalidMessage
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


def summary(token):
    status, body, _ = call("GET", "/ms05/v1/video-events/summary", token=token)
    assert status == 200, (status, body)
    return body


def run_cycle(token, wait=150):
    status, run, _ = call("POST", "/ms05/v1/runs", token=token)
    assert status == 202, (status, run)
    deadline = time.time() + wait
    while time.time() < deadline:
        state = call("GET", f"/ms05/v1/runs/{run['id']}", token=token)[1]
        if state["status"] in ("succeeded", "failed"):
            return state
        time.sleep(3)
    raise AssertionError("the quality run did not finish")


def counts(body):
    return {o: (body[o]["events"], body[o]["sessions"]) for o in ("simulation", "physical_unverified")}


def stream(token, source, n=14):
    for attempt in range(4):
        time.sleep(1.0 + attempt)
        try:
            ws = connect(URL, ssl=ssl_context, additional_headers=ORIGIN, open_timeout=15, close_timeout=5, max_size=2**22)
            break
        except (InvalidMessage, OSError):
            continue
    ws.send(json.dumps({"token": token, "source": source}))
    sid = json.loads(ws.recv(timeout=15))["session_id"]
    for data in frames[:n]:
        ws.send(data)
        ws.recv(timeout=30)
    ws.send(json.dumps({"action": "end"}))
    ws.recv(timeout=15)
    ws.close()
    return sid


q = login("quality", "ms05")
out = {}
if phase == "a":
    first = run_cycle(q)
    s1 = summary(q)
    second = run_cycle(q)
    s2 = summary(q)
    out = {"run1": first["status"], "run2": second["status"], "after_run1": counts(s1), "after_run2": counts(s2), "idempotent": counts(s1) == counts(s2), "cursors": {o: s2[o]["cursor"] for o in s2 if o in ("simulation", "physical_unverified")},
           "separation": {o: sorted(s2[o]["by_type"]) for o in ("simulation", "physical_unverified")}, "note": s2["note"], "video_in_run_summary": second["summary"].get("video_events")}
    Path("/out/ms05-video-a.json").write_text(json.dumps({"counts": counts(s2)}))
    assert first["status"] == "succeeded" and second["status"] == "succeeded" and out["idempotent"], out
    assert s2["simulation"]["events"] > 0 and s2["physical_unverified"]["events"] > 0, out
elif phase == "b":
    before = json.loads(Path("/out/ms05-video-a.json").read_text())["counts"]
    during = run_cycle(q)
    s = summary(q)
    out = {"run_status": during["status"], "video_in_run_summary": during["summary"].get("video_events"), "counts_during_outage": counts(s), "unchanged": {o: list(v) for o, v in counts(s).items()} == {o: list(v) for o, v in before.items()},
           "last_error": {o: s[o]["last_error"] for o in ("simulation", "physical_unverified")}}
    assert out["unchanged"] and all(out["last_error"].values()), out
else:
    before = json.loads(Path("/out/ms05-video-a.json").read_text())["counts"]
    q01, t02, t01 = q, login("operator", "ms02"), login("operator", "ms01")
    new = {}
    for source in ("simulation", "video_file"):
        sid = stream(t02, source)
        persisted = call("POST", "/ms01/v1/video-sessions", {"session_id": sid}, token=t01)
        assert persisted[0] in (200, 201), persisted[0]
        record = persisted[1]
        new[record["origin"]] = len(record["events"]) + len(record["tracks"])  # events + one abstention/analysis event per track, as MS01 derives them
    run = run_cycle(q)
    s = summary(q)
    delta = {o: s[o]["events"] - before[o][0] for o in before}
    out = {"run_status": run["status"], "resumed_after_outage": delta, "expected_from_the_two_new_sessions": new, "exact": delta == new, "last_error_cleared": {o: s[o]["last_error"] for o in ("simulation", "physical_unverified")}, "counts": counts(s)}
    assert run["status"] == "succeeded" and out["exact"] and not any(out["last_error_cleared"].values()), out
Path("/out/ms05-video-" + phase + ".json").write_text(json.dumps(out if phase != "a" else {**out, "counts": counts(s2)}, indent=1))
print(json.dumps(out, indent=1))
