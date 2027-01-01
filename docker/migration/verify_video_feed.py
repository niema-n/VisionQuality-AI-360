# ruff: noqa: E501
"""L15C.4B - the MS01 video-event feed for MS05, on the isolated services network (no gateway): machine identity only, simulation and physical kept apart.

  VQ360_IMAGE_TAG=net9 VQ360_ENABLE_DETECTOR=1 python docker/net4/net4.py run-internal docker/migration/verify_video_feed.py
"""
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


def call(method, url, body=None, token=None):
    request = urllib.request.Request(url, method=method, data=None if body is None else json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json", **({"Authorization": "Bearer " + token} if token else {})})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.status, json.loads(response.read() or b"null")
    except urllib.error.HTTPError as error:
        return error.code, error.read()[:200]


secret = open("/s/secrets/svc-ms05-analytics").read().strip()
status, pair = call("POST", "http://ms07-auth:8000/v1/auth/service-tokens", {"client_id": "svc-ms05-analytics", "client_secret": secret})
assert status == 200, status
token = pair["access_token"]
base = "http://inspections:8000/v1/analytics/video-events"
results = {}
status, page = call("GET", base + "?limit=500", token=token)
assert status == 200, (status, page)
events = page["events"]
results["feed"] = {"status": status, "events": len(events), "origins": sorted({e["origin"] for e in events}), "types": sorted({e["type"] for e in events}), "owner_field_present": any("owner" in e for e in events), "next": page["next_after_seq"] is not None or not events}
sim = call("GET", base + "?origin=simulation&limit=500", token=token)[1]["events"]
phys = call("GET", base + "?origin=physical_unverified&limit=500", token=token)[1]["events"]
results["origin_separation"] = {"simulation": len(sim), "physical_unverified": len(phys), "mixed_in_simulation": any(e["origin"] != "simulation" for e in sim), "mixed_in_physical": any(e["origin"] != "physical_unverified" for e in phys)}
seen, after = [], ""
while True:  # stable, complete paging by (persisted_at, session_id, seq)
    part = call("GET", base + f"?limit=2{after}", token=token)[1]
    if not part["events"]:
        break
    seen += [(e["session_id"], e["seq"]) for e in part["events"]]
    after = "&" + urllib.parse.urlencode({"after_time": part["next_after_time"], "after_id": part["next_after_id"], "after_seq": part["next_after_seq"]})
results["paging"] = {"events_paged": len(seen), "unique": len(set(seen)) == len(seen), "complete": len(seen) == len(events)}
user = call("POST", "http://ms07-auth:8000/v1/auth/login", {"username": "vq-operator", "password": open("/s/secrets/vq-operator-password").read().strip(), "audience": "vq360-ms01"})[1]["access_token"]
results["human_token_refused"] = call("GET", base, token=user)[0]
results["anonymous_refused"] = call("GET", base)[0]
ok = (results["feed"]["events"] > 0 and not results["feed"]["owner_field_present"] and not results["origin_separation"]["mixed_in_simulation"] and not results["origin_separation"]["mixed_in_physical"]
      and results["paging"]["unique"] and results["paging"]["complete"] and results["human_token_refused"] == 403 and results["anonymous_refused"] == 401)
Path("/out").mkdir(exist_ok=True)
Path("/out/video-feed.json").write_text(json.dumps({"results": results, "ok": ok}, indent=1))
print(json.dumps({"results": results, "ok": ok}, indent=1))
sys.exit(0 if ok else 1)
