# ruff: noqa: E501
"""L15C.4 T7 - SIMULATED video scenarios for the tracker with the REAL detector, in a throwaway container (offline, repo read-only).

  docker run --rm --network none -v <repo>:/repo:ro -v <out>:/out --entrypoint python vq360-ms02:net8 /repo/services/ms02-computer-vision/tools/tracking_simulation.py

Frames are synthetic strips of the 40 authorised simulation-pack photos (full-height tiles, like parts on a belt) sliding over a grey canvas along KNOWN paths (ground truth). It validates the
plumbing (detector -> tracker -> routing -> trace), identity continuity, counting and speed. It is NOT a physical validation: the pack photos are
tiles, not parts on a conveyor, 29/40 of them are copies of training images, and no real camera, lighting or motion blur is involved.
"""
import io
import json
import sys
from pathlib import Path
from statistics import median

sys.path[:0] = ["/repo/services/ms02-computer-vision", "/repo/services/ms02-computer-vision/src", "/repo/services/ms02-computer-vision/benchmark"]
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from ms02_vision.application import Vision  # noqa: E402
from ms02_vision.detection import OpenVinoDetector  # noqa: E402
from ms02_vision.live_tracking import TrackingSession  # noqa: E402
from ms02_vision.model_store import ModelStore, configure_cpu  # noqa: E402
from ms02_vision.settings import Settings  # noqa: E402
from ms02_vision.tracking import iou_matrix  # noqa: E402

REPO, OUT = Path("/repo"), Path("/out")
configure_cpu(4)
W, H, TILE_H = 640, 480, 480  # full-height tiles: the detector was trained on whole-frame photos, so each tile keeps roughly its native scale
pack = json.loads((REPO / "datasets/external/_simulation/pack/simulation_pack.json").read_text())
by_class: dict[str, list[Path]] = {}
for item in pack["images"]:
    by_class.setdefault(item["expected_class"], []).append(REPO / "datasets/external/_simulation/pack" / item["file"])
detector = OpenVinoDetector(REPO / "evidence/ms02-l15c2d/detector", 2)
settings = Settings(model_dir=REPO / "evidence/ms02-l09/models")
vision = Vision(settings, ModelStore(settings.model_dir, 2))
catalogue = {m["product"]: m for m in vision.catalogue()}


def tile(path: Path) -> Image.Image:
    im = Image.open(path).convert("RGB")
    return im.resize((round(im.width * TILE_H / im.height), TILE_H), Image.Resampling.BILINEAR)


def reference_instances(img: Image.Image) -> list[tuple[float, float, float, float]]:
    """A pack photo holds SEVERAL parts. The ground truth of a tile is therefore the set of instances the detector finds on the tile when it is
    static and fully visible (confidence >= 0.5): the tracker is then scored against detector-grounded truth that moves exactly with the tile,
    so this measures identity continuity and counting, NOT detector accuracy."""
    canvas = Image.new("RGB", (W, H), (114, 114, 114))
    left = (W - img.width) // 2
    canvas.paste(img, (left, 0))
    found = detector.detect(np.asarray(canvas), 0.5)
    return [(b[0] - left, b[1], b[2] - left, b[3]) for b in (d.bbox_xyxy for d in found)]


def make(id_: str, path: Path, motion) -> dict:
    img = tile(path)
    return {"id": id_, "tile": img, "path": motion, "instances": reference_instances(img)}


def render(objs: list[dict], t: int) -> tuple[bytes, list[tuple[str, tuple[float, float, float, float]]]]:
    """objs drawn in order (later = on top). Truth = instances at least 60 % visible (not clipped by the frame, not covered by a later object)."""
    canvas, truth = Image.new("RGB", (W, H), (114, 114, 114)), []
    rects = []
    for o in objs:
        pos = o["path"](t)
        rects.append(None if pos is None else (int(pos[0]), int(pos[1]), int(pos[0]) + o["tile"].width, int(pos[1]) + o["tile"].height))
        if pos is not None:
            canvas.paste(o["tile"], (int(pos[0]), int(pos[1])))
    for i, o in enumerate(objs):
        if rects[i] is None or o["id"] == "mask":
            continue
        for k, (bx1, by1, bx2, by2) in enumerate(o["instances"]):
            box = (bx1 + rects[i][0], by1 + rects[i][1], bx2 + rects[i][0], by2 + rects[i][1])
            area = (box[2] - box[0]) * (box[3] - box[1])
            inside = max(0.0, min(box[2], W) - max(box[0], 0)) * max(0.0, min(box[3], H) - max(box[1], 0))
            covered = 0.0
            for later in rects[i + 1 :]:
                if later is not None:
                    covered += max(0.0, min(box[2], later[2]) - max(box[0], later[0])) * max(0.0, min(box[3], later[3]) - max(box[1], later[1]))
            if area > 0 and (inside - covered) / area >= 0.6:
                truth.append((f"{o['id']}#{k}", (max(box[0], 0), max(box[1], 0), min(box[2], W), min(box[3], H))))
    out = io.BytesIO()
    canvas.save(out, "PNG")
    return out.getvalue(), truth


def play(name: str, objs: list[dict], frames: int, declared=None, line=None) -> dict:
    session = TrackingSession(detector, catalogue, declared, line, "simulation")
    gt_ids: dict[str, list[int]] = {}
    gt_frames: dict[str, int] = {}
    last_assigned: dict[str, int] = {}
    visible_prev: dict[str, bool] = {}
    switches = frag = 0
    matched_track_ids: set[int] = set()
    ms, detect_ms, reasons, flagged, last = [], [], set(), False, {}
    for t in range(frames):
        data, truth = render(objs, t)
        res = session.process(data, settings)
        last = res
        ms.append(res["timing_ms"]["total"])
        detect_ms.append(res["timing_ms"]["detect"])
        flagged |= res["conformity_claimed"] is not False
        reasons |= {tr["route"]["reason"] for tr in res["tracks"]}
        vis = [tr for tr in res["tracks"] if tr["state"] == "visible"]
        seen = set()
        if truth and vis:
            iou = iou_matrix(np.array([b for _, b in truth], float), np.array([tr["bbox_xyxy"] for tr in vis], float))
            for gi, (gid, _) in enumerate(truth):
                ti = int(iou[gi].argmax())
                if iou[gi, ti] >= 0.5:
                    tid = vis[ti]["id"]
                    seen.add(gid)
                    matched_track_ids.add(tid)
                    if gid in last_assigned and last_assigned[gid] != tid:
                        switches += 1
                    last_assigned[gid] = tid
                    if tid not in gt_ids.setdefault(gid, []):
                        gt_ids[gid].append(tid)
        for gid, _ in truth:
            gt_frames[gid] = gt_frames.get(gid, 0) + 1
            if visible_prev.get(gid) and gid not in seen:
                frag += 1
            visible_prev[gid] = gid in seen
        for gid in list(visible_prev):
            if gid not in {g for g, _ in truth}:
                visible_prev[gid] = False
    summary = session.summary()
    expected = sum(1 for n in gt_frames.values() if n >= 5)  # instances visible for at least 5 frames
    confirmed = summary["counts"]["unique_tracks_confirmed"]
    covered = sum(1 for g, n in gt_frames.items() if n >= 5 and g in gt_ids)
    return {"scenario": name, "frames": frames, "ground_truth_instances": expected, "ground_truth_instances_tracked": covered, "unique_tracks_confirmed": confirmed, "count_error": confirmed - expected,
            "extra_tracks_never_matched_to_truth": len(session.tracker.ever_confirmed) - len(matched_track_ids & set(session.tracker.ever_confirmed)), "id_switches": switches, "fragmentations": frag,
            "tracks_per_instance": {g: len(v) for g, v in gt_ids.items()}, "counts_by_class": summary["counts"]["by_class_at_confirmation"], "exits": summary["counts"]["exits"], "line_crossings": summary["counts"]["line_crossings"],
            "latency_ms": {"p50": round(median(ms), 1), "p95": round(float(np.quantile(ms, 0.95)), 1), "detect_p50": round(median(detect_ms), 1)}, "server_fps_last": last.get("server_fps"), "route_reasons": sorted(reasons),
            "conformity_ever_claimed": flagged, "chain_head": summary["chain_head"][:16], "dropped": summary["frames_dropped"]}


def lin(x0, y0, dx, dy, t0=0, t1=10**9):
    return lambda t: (x0 + dx * (t - t0), y0 + dy * (t - t0)) if t0 <= t < t1 else None


bolts, nuts, screws, washers = (by_class[c] for c in ("Bolt", "Nut", "Screw", "Washer"))
results = []
if "--sweep" in sys.argv:  # speed sweep: the same belt at growing displacement per PROCESSED frame (= slower sampling), to find where identities break
    sweep = []
    tiles_sw = [bolts[1], nuts[1], screws[1], washers[1]]
    objs_cache = {}
    for step in (8, 16, 24, 32, 48, 64):
        objs = [make(f"p{i}", tiles_sw[i], lin(-280 - 330 * i, 0, step, 0)) for i in range(4)]
        r = play(f"belt_step_{step}px", objs, int(1900 / step) + 12, line=("x", 0.5))
        sweep.append({k: r[k] for k in ("scenario", "frames", "ground_truth_instances", "unique_tracks_confirmed", "count_error", "id_switches", "fragmentations", "latency_ms")} | {"px_per_processed_frame": step})
        print(json.dumps(sweep[-1]))
    (OUT / "tracking_speed_sweep.json").write_text(json.dumps({"simulation": True, "physical_validation": False, "results": sweep}, indent=1))
    raise SystemExit(0)
# A: two static parts side by side (counting without duplicates)
results.append(play("A_static_two_tiles", [make("bolt", bolts[0], lin(30, 0, 0, 0)), make("nut", nuts[0], lin(340, 0, 0, 0))], 40))
# B: a belt of four tiles (entries, exits, virtual line at 50 % of the width)
tiles = [bolts[1], nuts[1], screws[1], washers[1]]
results.append(play("B_belt_four_tiles", [make(f"p{i}", tiles[i], lin(-280 - 330 * i, 0, 8, 0)) for i in range(4)], 230, line=("x", 0.5)))
# C: one tile hidden by a grey mask for 12 frames (shorter than the 30-frame buffer): the same ids are expected
mask = lambda t0, t1: {"id": "mask", "tile": Image.new("RGB", (330, 480), (114, 114, 114)), "path": lin(150, 0, 0, 0, t0=t0, t1=t1), "instances": []}  # noqa: E731
results.append(play("C_short_occlusion_12_frames", [make("screw", screws[3], lin(-250, 0, 6, 0)), mask(40, 52)], 120))
# D: the same hidden for 40 frames (longer than the buffer): NEW ids are the documented behaviour
results.append(play("D_long_occlusion_40_frames", [make("screw", screws[3], lin(-250, 0, 2, 0)), mask(100, 140)], 260))
# E: two tiles passing each other in opposite directions (partial overlap, the later tile drawn on top)
results.append(play("E_opposite_directions_overlap", [make("bolt", bolts[2], lin(-270, 0, 7, 0)), make("nut", nuts[2], lin(640, 0, -7, 0))], 130))
(OUT / "tracking_simulation.json").write_text(json.dumps({"simulation": True, "physical_validation": False, "detector_sha256": detector.info()["weights_sha256"], "results": results}, indent=1))
for r in results:
    print(json.dumps({k: r[k] for k in ("scenario", "ground_truth_instances", "ground_truth_instances_tracked", "unique_tracks_confirmed", "count_error", "extra_tracks_never_matched_to_truth", "id_switches", "fragmentations", "counts_by_class", "exits", "line_crossings", "latency_ms", "route_reasons", "conformity_ever_claimed")}))
