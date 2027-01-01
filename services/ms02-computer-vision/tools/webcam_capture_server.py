"""Guided webcam capture for the pilot: a local page that shoots the angles, checks quality and writes the manifest.

  webcam_capture_server.py --plan pilot_plan.csv --session PILOT-S01 --captures captures --manifests manifests
      --operator <initials> --camera-id <camera> --lighting "diffuse 5000K" --background "matte grey"
      --consent-ref <ref> [--port 8765]
Then open the printed address (127.0.0.1 only, one-time token in the URL), press "Démarrer la caméra" and follow the
instruction on screen. For each part of the session the page asks the angles in order (top, side, 45 degrees, head
close-up), then the scene shots (several parts together, clutter, occlusion, empty background) that the manifest rules
need. With "capture automatique" a shot is taken when the picture is sharp, lit, not saturated, steady for about
a second
and the part has been moved since the previous shot, so the same pose is never shot twice.

What is automated, with the existing tools: file names and part, scene and class fields come from the plan and the
guided step; SHA-256, resolution, UTC time and bursts come from webcam_collection.init_manifest; the manifest
manifests/<session>.csv is rewritten after every accepted shot; `validate --plan` runs on demand (/api/state).
Refused before saving: not a JPEG, a shortest side under 720 px, blur, brightness, saturation below the thresholds,
a byte-identical image, a near duplicate (difference hash within --near of an earlier shot of the same part), a part
not in this session, an unknown scene, and a camera whose name says `fake` (only --allow-fake-device, for tests).
The browser measures blur, brightness and the hash; the server re-checks them against the same thresholds and the file
itself, so a wrong client cannot save a file the rules refuse. Standard library only. Nothing leaves the machine.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import importlib.util
import json
import secrets
import sys
import threading
import urllib.parse
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("webcam_collection", HERE / "webcam_collection.py")
wc = importlib.util.module_from_spec(spec)
sys.modules["webcam_collection"] = wc
spec.loader.exec_module(wc)

ANGLES = [
    {"id": "top", "text": "Vue de dessus, pièce à plat"},
    {"id": "side", "text": "Vue de côté, pièce à plat"},
    {"id": "oblique", "text": "Vue oblique à 45°"},
    {"id": "end", "text": "Gros plan de la tête ou de l’extrémité"},
]
SCENE_SHOTS = [
    {"scene": "multi", "text": "Plusieurs pièces de la session ensemble, bien séparées"},
    {"scene": "clutter", "text": "Pièces en tas désordonné"},
    {"scene": "occlusion", "text": "Une pièce partiellement masquée par une autre"},
    {"scene": "empty", "text": "Fond vide, sans aucune pièce"},
]
LIMITS = {"blur_min": 60.0, "light_lo": 50.0, "light_hi": 205.0, "clip_max": 0.04, "near": 4, "max_bytes": 16 * 1024**2}


def required_scenes(singles: int) -> tuple[int, int]:
    """Smallest multi-part and empty shot counts that make the manifest meet the scene-mix rules."""
    for multi in range(singles * 2 + 3):
        for empty in range(1, singles + 3):
            total = singles + multi + empty
            if multi >= wc.MIN_MULTI_SHARE * total and empty >= wc.MIN_EMPTY_SHARE * total:
                return multi, empty
    raise ValueError("no scene mix satisfies the rules")


class Refused(Exception):
    """A capture that the rules do not accept; `reason` is shown to the operator."""

    def __init__(self, reason: str, status: int = 422):
        super().__init__(reason)
        self.reason, self.status = reason, status


def hamming(left: str, right: str) -> int:
    return (int(left, 16) ^ int(right, 16)).bit_count()


class CaptureSession:
    def __init__(self, plan: list[dict], session: str, captures: Path, manifests: Path, constants: dict,
                 limits: dict | None = None, angles: int = 4, scene_counts: dict | None = None,
                 allow_fake_device: bool = False):  # fmt: skip
        self.parts = [p for p in plan if p["session_id"] == session]
        if not self.parts:
            raise ValueError(f"session {session!r} is not in the plan")
        self.plan, self.session, self.constants = plan, session, {**constants, "session_id": session}
        self.dir, self.manifest_path = captures / session, manifests / f"{session}.csv"
        self.dir.mkdir(parents=True, exist_ok=True)
        manifests.mkdir(parents=True, exist_ok=True)
        self.limits = {**LIMITS, **(limits or {})}
        self.angles = ANGLES[:angles]
        multi, empty = required_scenes(len(self.parts) * len(self.angles))
        third = -(-multi // 3)
        defaults = {"multi": third, "clutter": third, "occlusion": max(1, multi - 2 * third), "empty": empty}
        self.scene_counts = {**defaults, **(scene_counts or {})}
        self.allow_fake = allow_fake_device
        self.lock = threading.Lock()
        self.events_path = self.dir / "capture_events.jsonl"
        self.events = [json.loads(line) for line in self.events_path.read_text(encoding="utf-8").splitlines()] \
            if self.events_path.is_file() else []  # fmt: skip

    def class_of(self, part_id: str) -> str:
        return next(p["class"] for p in self.parts if p["part_id"] == part_id)

    def accept(self, meta: dict, jpeg: bytes) -> dict:
        with self.lock:
            return self._accept(meta, jpeg)

    def _accept(self, meta: dict, jpeg: bytes) -> dict:
        lim, scene, part = self.limits, meta.get("scene"), meta.get("part_id")
        label = str((meta.get("track") or {}).get("label", "")).lower()
        if "fake" in label and not self.allow_fake:
            raise Refused("the camera reports itself as a fake device: no simulated image may enter the capture set")
        if scene not in wc.SCENES:
            raise Refused(f"unknown scene {scene!r}")
        if scene != "empty" and part not in {p["part_id"] for p in self.parts}:
            raise Refused(f"part {part!r} is not in session {self.session}")
        if not jpeg.startswith(b"\xff\xd8") or len(jpeg) > lim["max_bytes"]:
            raise Refused("not a JPEG, or larger than the limit")
        sha = hashlib.sha256(jpeg).hexdigest()
        for old in self.events:
            if old["sha256"] == sha:
                raise Refused(f"byte-identical to {old['file']}")
        m = meta.get("metrics") or {}
        for need in ("blur", "brightness", "clipped", "dhash"):
            if need not in m:
                raise Refused(f"missing measurement {need}")
        if m["blur"] < lim["blur_min"]:
            raise Refused(f"too blurred ({m['blur']} < {lim['blur_min']})")
        if not lim["light_lo"] <= m["brightness"] <= lim["light_hi"]:
            raise Refused(f"brightness {m['brightness']} outside [{lim['light_lo']}, {lim['light_hi']}]")
        if m["clipped"] > lim["clip_max"]:
            raise Refused(f"saturated or black area {m['clipped']:.3f} > {lim['clip_max']}")
        same = [e for e in self.events if e.get("part_id") == part and e["scene"] == scene]
        for old in same:
            if hamming(old["dhash"], m["dhash"]) <= lim["near"]:
                raise Refused(f"near duplicate of {old['file']}: move or turn the part")
        seq = 1 + sum(1 for e in same if e["shot"] == meta["shot"])
        name = f"{part or 'EMPTY'}_{meta['shot']}_{seq:02d}.jpg"
        path = self.dir / name
        path.write_bytes(jpeg)
        try:
            width, height = wc.image_size(path)
            if min(width, height) < wc.MIN_SIDE:
                raise Refused(f"{width}x{height}: the shortest side must be at least {wc.MIN_SIDE} px")
        except (wc.ManifestError, Refused) as error:
            path.unlink()
            raise error if isinstance(error, Refused) else Refused(str(error)) from None
        classes = [self.class_of(part)] if scene == "single" else sorted(
            {self.class_of(p) for p in meta.get("parts_in_scene", []) if p in {x["part_id"] for x in self.parts}})
        event = {
            "file": name, "sha256": sha, "part_id": part or "", "scene": scene, "shot": meta["shot"],
            "classes": classes if scene != "empty" else [], "dhash": m["dhash"], "metrics": m,
            "auto": bool(meta.get("auto")), "track": meta.get("track"), "utc": datetime.now(UTC).isoformat(),
        }
        self.events.append(event)
        with self.events_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(event) + "\n")
        self.write_manifest()
        return {"file": name, "sha256": sha}

    def write_manifest(self) -> list[dict]:
        rows = wc.init_manifest(self.dir, self.constants)
        by_file = {e["file"]: e for e in self.events}
        for row in rows:
            event = by_file.get(row["image"])
            if event:
                row.update({
                    "part_id": event["part_id"], "scene_type": event["scene"],
                    "classes_present": ";".join(event["classes"]), "notes": f"guided:{event['shot']}",
                })
        with self.manifest_path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=wc.FIELDS)
            writer.writeheader()
            writer.writerows(rows)
        return rows

    def state(self) -> dict:
        rows = wc.read_manifest(self.manifest_path) if self.manifest_path.is_file() else []
        total = len(rows) or 1
        scenes = {s: sum(1 for r in rows if r["scene_type"] == s) for s in wc.SCENES}
        progress: dict = {}
        for event in self.events:
            if event["part_id"]:
                slot = progress.setdefault(event["part_id"], {})
                slot[event["scene"]] = slot.get(event["scene"], 0) + 1
        scene_have = {s: scenes[s] for s in ("multi", "clutter", "occlusion", "empty")}
        problems = wc.validate(rows, self.dir)["problems"] if rows else []
        with_plan = wc.validate_plan(rows, self.plan) if rows else []
        return {
            "session": self.session, "parts": self.parts, "angles": self.angles, "min_side": wc.MIN_SIDE,
            "scene_shots": [{**s, "count": self.scene_counts[s["scene"]]} for s in SCENE_SHOTS],
            "scene_counts": scene_have, "progress": progress, "images": len(rows),
            "mix": {"empty_pct": round(100 * scenes["empty"] / total), "multi_pct": round(100 * (
                scenes["multi"] + scenes["clutter"] + scenes["occlusion"]) / total)},
            "problems": problems + with_plan,
        }  # fmt: skip


def make_handler(session: CaptureSession, token: str, port: int):
    page = (HERE / "capture_ui" / "index.html").read_bytes()
    origins = {f"http://127.0.0.1:{port}", f"http://localhost:{port}"}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # quiet
            pass

        def reply(self, status: int, body: bytes, kind: str = "application/json"):
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def authorised(self) -> bool:
            origin = self.headers.get("Origin")
            return self.headers.get("X-Token") == token and (origin is None or origin in origins)

        def do_GET(self):
            url = urllib.parse.urlparse(self.path)
            if url.path == "/" and urllib.parse.parse_qs(url.query).get("t") == [token]:
                return self.reply(200, page, "text/html; charset=utf-8")
            if url.path == "/api/state" and self.authorised():
                return self.reply(200, json.dumps(session.state()).encode())
            self.reply(403, b'{"reason": "forbidden"}')

        def do_POST(self):
            if self.path != "/api/capture" or not self.authorised():
                return self.reply(403, b'{"reason": "forbidden"}')
            length = int(self.headers.get("Content-Length") or 0)
            if not 0 < length <= LIMITS["max_bytes"]:
                return self.reply(413, b'{"reason": "body size"}')
            try:
                meta = json.loads(urllib.parse.unquote(self.headers.get("X-Meta", "{}")))
                result = session.accept(meta, self.rfile.read(length))
                self.reply(201, json.dumps(result).encode())
            except Refused as refused:
                self.reply(refused.status, json.dumps({"reason": refused.reason}).encode())
            except (ValueError, KeyError, TypeError):
                self.reply(400, b'{"reason": "malformed request"}')

    return Handler


def serve(session: CaptureSession, port: int = 8765, token: str | None = None) -> tuple[ThreadingHTTPServer, str]:
    token = token or secrets.token_urlsafe(16)
    server = ThreadingHTTPServer(("127.0.0.1", port), BaseHTTPRequestHandler)
    server.RequestHandlerClass = make_handler(session, token, server.server_port)  # the real port, also for port 0
    return server, token


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--session", required=True)
    parser.add_argument("--captures", type=Path, required=True)
    parser.add_argument("--manifests", type=Path, required=True)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--angles", type=int, default=4, choices=range(1, len(ANGLES) + 1))
    parser.add_argument("--allow-fake-device", action="store_true", help="tests only")
    for name in ("operator", "camera_id", "lighting", "background", "consent_ref"):
        parser.add_argument("--" + name.replace("_", "-"), required=True)
    for name, default in (("lot_id", "PILOT"), ("exposure_ms", "auto"), ("white_balance_k", "auto"),
                          ("focus_locked", "no"), ("scale_target_outside_boxes", "yes")):
        parser.add_argument("--" + name.replace("_", "-"), default=default)
    args = parser.parse_args()
    try:
        with args.plan.open(encoding="utf-8-sig", newline="") as handle:
            plan = list(csv.DictReader(handle))
        keys = ("operator", "camera_id", "lighting", "background", "consent_ref", "lot_id", "exposure_ms",
                "white_balance_k", "focus_locked", "scale_target_outside_boxes")
        session = CaptureSession(plan, args.session, args.captures, args.manifests, {k: getattr(args, k) for k in keys},
                                 angles=args.angles, allow_fake_device=args.allow_fake_device)
        server, token = serve(session, args.port)
    except (OSError, ValueError) as error:
        print(f"refused: {error}", file=sys.stderr)
        return 2
    print(f"Capture page: http://127.0.0.1:{args.port}/?t={token}   (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
