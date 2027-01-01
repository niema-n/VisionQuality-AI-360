"""DEP.3C.C: simulated video flow under bounded load, measured on the client side (run inside the gateway of an isolated stack).

One sequential stream (per-frame latency, FPS) then three concurrent streams (the limit), each fed with the synthetic belt-motion
pack of authorised dataset photos. SIMULATION: nothing is a physical capture. Writes /out/video-metrics.json; the host-side
comparison with vq360_video_* is done by compare_video.py. No model, threshold or MS02 behaviour is changed.
"""
# ruff: noqa: E501

import json
import os
import statistics
import sys
import threading
import time
from pathlib import Path

from websockets.sync.client import connect

sys.path.insert(0, "/g")
from gw import CONTEXT, SECRETS, call  # noqa: E402

URL = "wss://127.0.0.1:8443/ms02/v1/live/tracking"
ORIGIN = {"Origin": os.environ.get("VQ_ORIGIN", "https://127.0.0.1:9743")}
PACK = Path("/ds/external/_simulation/tracking_pack")
FRAMES = [(PACK / f"TRK-{i:04d}.png").read_bytes() for i in range(2, 42)]


def token():
    password = (SECRETS / "vq-operator-password").read_text().strip()
    status, pair, _h = call("POST", "/ms07/v1/auth/login", {"username": "vq-operator", "password": password, "audience": "vq360-ms02"})
    assert status == 200, status
    return pair["access_token"]


def stream(tok, count, out):
    ws = connect(URL, ssl=CONTEXT, additional_headers=ORIGIN, open_timeout=15, close_timeout=5, max_size=2**22)
    ws.send(json.dumps({"token": tok, "source": "simulation"}))
    assert json.loads(ws.recv(timeout=15))["status"] == "ready"
    latencies, statuses, started = [], {}, time.perf_counter()
    for data in FRAMES[:count]:
        t0 = time.perf_counter()
        ws.send(data)
        reply = json.loads(ws.recv(timeout=30))
        latencies.append((time.perf_counter() - t0) * 1000)
        statuses[reply["status"]] = statuses.get(reply["status"], 0) + 1
    elapsed = time.perf_counter() - started
    ws.send(json.dumps({"action": "end"}))
    ws.recv(timeout=15)
    ws.close()
    latencies.sort()
    out.append({"frames": count, "statuses": statuses, "fps": round(count / elapsed, 2), "p50_ms": round(statistics.median(latencies), 1),
                "p95_ms": round(latencies[int(0.95 * (len(latencies) - 1))], 1)})


tok = token()
single = []
stream(tok, 40, single)
time.sleep(3)
concurrent = []
threads = [threading.Thread(target=stream, args=(token(), 20, concurrent)) for _ in range(3)]
for thread in threads:
    thread.start()
    time.sleep(0.5)
for thread in threads:
    thread.join()
result = {"mode": "SIMULATION", "single": single[0], "concurrent": concurrent, "sessions": 4, "frames_sent": 40 + 3 * 20}
json.dump(result, open("/out/video-metrics.json", "w"), indent=1)
print(json.dumps(result)[:900])
