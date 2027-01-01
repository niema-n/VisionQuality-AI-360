# ruff: noqa: E501
"""L15C.4B T4 - asynchronous experimental analysis per track with the REAL frozen anomaly models, in a throwaway container (offline, repo read-only).

  docker run --rm --network none -v <repo>:/repo:ro -v <out>:/out --entrypoint python vq360-ms02:net9 /repo/services/ms02-computer-vision/tools/video_analysis_isolated_check.py

The detector is SCRIPTED (it labels the whole frame "Nut", or "Screw" for the Screw run): the real detector never calls an MVTec metal nut a Nut (domain gap), so this checks the plumbing - policy gate, one
analysis per track, asynchrony, abstentions, the Screw NO-GO - not accuracy. Only TRAIN images of the anomaly datasets are used.
"""
import io
import json
import sys
import time
from pathlib import Path
from statistics import median

sys.path[:0] = ["/repo/services/ms02-computer-vision", "/repo/services/ms02-computer-vision/src", "/repo/services/ms02-computer-vision/benchmark"]
from PIL import Image  # noqa: E402

from ms02_vision.application import Vision  # noqa: E402
from ms02_vision.detection import STATUS, Detection  # noqa: E402
from ms02_vision.live_tracking import TrackingSession  # noqa: E402
from ms02_vision.model_store import ModelStore, configure_cpu  # noqa: E402
from ms02_vision.settings import Settings  # noqa: E402

REPO = Path("/repo")
configure_cpu(4)
settings = Settings(model_dir=REPO / "evidence/ms02-l09/models")
vision = Vision(settings, ModelStore(settings.model_dir, 2))
catalogue = {m["product"]: m for m in vision.catalogue()}


class Scripted:
    def __init__(self, width, height, label="Nut"):
        self.box, self.label = (width * 0.05, height * 0.05, width * 0.95, height * 0.95), label

    def detect(self, rgb, conf=0.25):
        return [Detection(self.label, 0.9, self.box)]

    def info(self):
        return {"status": STATUS, "promoted": False, "weights_sha256": "a" * 64}


def frames(folder, n):
    out = []
    for path in sorted(folder.glob("*.png"))[:n]:
        buf = io.BytesIO()
        Image.open(path).convert("RGB").save(buf, "PNG")
        out.append(buf.getvalue())
    return out


def play(declared, images, analyze=True, label="Nut"):
    width, height = Image.open(io.BytesIO(images[0])).size
    session = TrackingSession(Scripted(width, height, label), catalogue, declared, None, "simulation", owner="o", vision=vision, analyze=analyze, config=settings)
    ms, statuses = [], []
    for data in images:
        started = time.perf_counter()
        reply = session.process(data, settings)
        ms.append((time.perf_counter() - started) * 1000)
        track = reply["tracks"][0] if reply["tracks"] else None
        statuses.append(track["analysis"]["status"] if track else "no_track")
        time.sleep(0.04)
    deadline = time.time() + 20
    while session.analysis and any(a["status"] == "pending" for a in session.analysis.values()) and time.time() < deadline:
        time.sleep(0.1)
    record = session.record("client_end")
    return {"declared": declared, "frames": len(images), "analysis_by_frame": statuses, "analyses_submitted": len(session.analysis), "tracks": [{k: t[k] for k in ("id", "outcome", "route_reason", "analysis")} for t in record["tracks"]],
            "analyses": record["analyses"], "frame_ms_median": round(median(ms), 1), "frame_ms_max": round(max(ms), 1), "conformity_claimed": record["conformity_claimed"]}


metal = frames(REPO / "datasets/metal_nut/train/good", 18)
screw = frames(REPO / "datasets/screw/train/good", 12)
results = {"metal_nut_declared_analysis_on": play("metal_nut", metal), "metal_nut_declared_analysis_off": play("metal_nut", metal, analyze=False), "screw_declared_analysis_on": play("screw", screw, label="Screw"),
           "undeclared_cannot_enable": "a handshake with analyze=true and no declared product is refused (parse_handshake, unit-tested)"}
on = results["metal_nut_declared_analysis_on"]
results["checks"] = {"exactly_one_analysis_for_the_track": on["analyses_submitted"] == 1 and on["analyses"]["done"] == 1, "never_conformity": not on["conformity_claimed"] and all(t["analysis"].get("conformity_claimed") is not True for t in on["tracks"]),
                     "outcome_is_a_signal_not_a_conformity": on["tracks"][0]["outcome"] in ("no_anomaly_signal_experimental", "anomaly_suspected", "human_review_required"), "screw_never_analysed": results["screw_declared_analysis_on"]["analyses_submitted"] == 0 and results["screw_declared_analysis_on"]["tracks"][0]["route_reason"] == "model_not_qualified",
                     "analysis_off_means_none": results["metal_nut_declared_analysis_off"]["analyses_submitted"] == 0, "stream_not_blocked": on["frame_ms_max"] < 1500}
Path("/out").mkdir(exist_ok=True)
Path("/out/video_analysis_isolated_check.json").write_text(json.dumps(results, indent=1, default=str))
print(json.dumps({"checks": results["checks"], "on": {k: on[k] for k in ("analysis_by_frame", "analyses", "frame_ms_median", "frame_ms_max")}, "tracks": on["tracks"], "screw": results["screw_declared_analysis_on"]["tracks"]}, indent=1, default=str)[:3500])
sys.exit(0 if all(results["checks"].values()) else 1)
