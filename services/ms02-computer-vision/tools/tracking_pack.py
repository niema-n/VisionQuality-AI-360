# ruff: noqa: E501
"""L15C.4 - build a SIMULATION pack of belt frames (authorised dataset photos sliding over a grey canvas) for the portal's Simulation mode.

  .venv-train/Scripts/python.exe services/ms02-computer-vision/tools/tracking_pack.py [--frames 120] [--step 14]

Output: datasets/external/_simulation/tracking_pack/ (git-ignored) with TRK-0001.png ... and `simulation_pack.json` (`"simulation": true`). The photos are
the 40-image simulation pack; the motion is synthetic. It exercises the video tracking path and is NOT a physical validation.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from PIL import Image

REPO = Path(__file__).resolve().parents[3]
W, H = 640, 480


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--frames", type=int, default=120)
    ap.add_argument("--step", type=int, default=14, help="pixels per frame")
    ap.add_argument("--out", type=Path, default=REPO / "datasets/external/_simulation/tracking_pack")
    a = ap.parse_args()
    pack = json.loads((REPO / "datasets/external/_simulation/pack/simulation_pack.json").read_text(encoding="utf-8"))
    by_class: dict[str, list[dict]] = {}
    for item in pack["images"]:
        by_class.setdefault(item["expected_class"], []).append(item)
    chosen = [by_class["Bolt"][1], by_class["Nut"][1], by_class["Screw"][1], by_class["Washer"][1]]  # the belt scenario B of tracking_simulation.py
    tiles = []
    for item in chosen:
        im = Image.open(REPO / "datasets/external/_simulation/pack" / item["file"]).convert("RGB")
        tiles.append((item, im.resize((round(im.width * H / im.height), H), Image.Resampling.BILINEAR)))
    a.out.mkdir(parents=True, exist_ok=True)
    images = []
    for t in range(a.frames):
        canvas = Image.new("RGB", (W, H), (114, 114, 114))
        for i, (_, tile) in enumerate(tiles):
            x = -280 - 330 * i + a.step * t
            if -tile.width < x < W:
                canvas.paste(tile, (x, 0))
        name = f"TRK-{t + 1:04d}.png"
        canvas.save(a.out / name, "PNG")
        images.append({"file": name, "expected_class": "belt scenario (4 photos, several parts each)", "source": "tracking_pack (synthetic motion of simulation-pack photos)", "sha256": hashlib.sha256((a.out / name).read_bytes()).hexdigest()})
    manifest = {"simulation": True, "notice": "Synthetic belt motion of authorised dataset photos. Not a physical capture; not a validation.", "not_for": ["webcam qualification", "physical validation", "training"], "frames": a.frames,
                "step_px_per_frame": a.step, "photos": [c["file"] for c, _ in tiles], "images": images}
    (a.out / "simulation_pack.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    print(json.dumps({"out": str(a.out), "frames": a.frames, "photos": manifest["photos"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
