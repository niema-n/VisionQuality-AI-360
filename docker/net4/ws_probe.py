# ruff: noqa: E501, E702, E701, B023
"""L16.F.D probe run inside the main gateway namespace by docker/migration/qualify_main.py (simulation data only)."""

import json
import os
import statistics
import sys
import threading
import time
from pathlib import Path

from websockets.sync.client import connect

sys.path.insert(0, "/g")
from gw import CONTEXT, SECRETS, call

URL = "wss://127.0.0.1:8443/ms02/v1/live/tracking"
ORIGIN = {"Origin": os.environ.get("VQ_ORIGIN", "https://127.0.0.1:9543")}
PACK = Path("/ds/external/_simulation/tracking_pack")
FRAMES = [(PACK / f"TRK-{i:04d}.png").read_bytes() for i in range(2, 42)]


def token():
    pw = (SECRETS / "vq-operator-password").read_text().strip()
    s, pair, _ = call(
        "POST", "/ms07/v1/auth/login", {"username": "vq-operator", "password": pw, "audience": "vq360-ms02"}
    )
    assert s == 200, s
    return pair if os.environ.get("PAIR") else pair["access_token"]


mode = sys.argv[1]
if mode == "handshake":
    n = int(sys.argv[2])
    fails = []
    toks = [token() for _ in range(3)]
    for _trial in range(n):
        res = [None] * 3

        def one(i):
            t0 = time.perf_counter()
            try:
                ws = connect(URL, ssl=CONTEXT, additional_headers=ORIGIN, open_timeout=15, close_timeout=2)
                ws.send(json.dumps({"token": toks[i], "source": "simulation"}))
                r = json.loads(ws.recv(timeout=15))
                ws.close()
                res[i] = ("ok", r.get("status"), round(time.perf_counter() - t0, 3))
            except Exception as e:
                res[i] = ("fail", type(e).__name__ + ": " + str(e)[:80], round(time.perf_counter() - t0, 3))

        th = [threading.Thread(target=one, args=(i,)) for i in range(3)]
        [t.start() for t in th]
        [t.join() for t in th]
        fails += [r for r in res if r[0] == "fail"]
        time.sleep(1.5)
    print(
        json.dumps({"mode": "handshake", "trials": n, "streams": 3 * n, "failures": len(fails), "samples": fails[:5]})
    )
    sys.exit()
fps = float(sys.argv[2])
streams = int(sys.argv[3])
count = int(sys.argv[4])
out = []


def stream(pair, idx):
    tok = pair["access_token"]
    refresh = pair["refresh_token"]
    renewals = 0
    rec = {"idx": idx, "statuses": {}, "codes": {}, "lat": [], "err": None}
    try:
        tc = time.perf_counter()
        try:
            ws = connect(URL, ssl=CONTEXT, additional_headers=ORIGIN, open_timeout=15, close_timeout=5, max_size=2**22)
        except Exception:
            rec["connect_s"] = round(time.perf_counter() - tc, 3)
            raise
        rec["connect_s"] = round(time.perf_counter() - tc, 3)
        ws.send(json.dumps({"token": tok, "source": "simulation"}))
        r = json.loads(ws.recv(timeout=15))
        assert r["status"] == "ready", r
        start = time.perf_counter()
        period = 1.0 / fps
        for i in range(count):
            slot = start + i * period
            wait = slot - time.perf_counter()
            if wait > 0:
                time.sleep(wait)
            t0 = time.perf_counter()
            ws.send(FRAMES[i % len(FRAMES)])
            while True:
                reply = json.loads(ws.recv(timeout=30))
                if reply["status"] == "reauth_requested":
                    sc, np_, _ = call("POST", "/ms07/v1/auth/refresh", {"refresh_token": refresh})
                    assert sc == 200, sc
                    refresh = np_["refresh_token"]
                    ws.send(json.dumps({"action": "refresh", "token": np_["access_token"]}))
                    renewals += 1
                    continue
                if reply["status"] == "reauth_ok":
                    continue
                break
            rec["lat"].append((time.perf_counter() - t0) * 1000)
            rec["statuses"][reply["status"]] = rec["statuses"].get(reply["status"], 0) + 1
            if reply["status"] == "error":
                rec["codes"][reply.get("code")] = rec["codes"].get(reply.get("code"), 0) + 1
        rec["dur"] = time.perf_counter() - start
        rec["renewals"] = renewals
        ws.send(json.dumps({"action": "end"}))
        ws.recv(timeout=15)
        ws.close()
    except Exception as e:
        rec["err"] = type(e).__name__ + ": " + str(e)[:90]
    out.append(rec)


os.environ["PAIR"] = "1"
toks = [token() for _ in range(streams)]
th = [threading.Thread(target=stream, args=(toks[i], i)) for i in range(streams)]
for t in th:
    t.start()
    time.sleep(0.3)
for t in th:
    t.join()
rows = []
for r in out:
    lat = sorted(r["lat"])
    done = r["statuses"].get("tracking", 0)
    rows.append(
        {
            "idx": r["idx"],
            "err": r["err"],
            "sent": len(lat),
            "tracking": done,
            "statuses": r["statuses"],
            "codes": r["codes"],
            "renewals": r.get("renewals"),
            "connect_s": r.get("connect_s"),
            "fps_effective": round(done / r["dur"], 2) if r.get("dur") else None,
            "p50": round(statistics.median(lat), 1) if lat else None,
            "p95": round(lat[int(0.95 * (len(lat) - 1))], 1) if lat else None,
        }
    )
print(json.dumps({"mode": "paced", "fps": fps, "streams": streams, "rows": rows}))
