# ruff: noqa: E501
"""Authorized WebSocket video session: detector -> ByteTrack -> per-track routing WITH abstention. Exploratory, never a conformity signal.

Same perimeter as `/v1/live` (allowed origins, bounded concurrent streams, JWT handshake, token re-verified on every frame so a revoked or
expired session stops the stream, `inspections:create`). One tracker, one hash chain and one counter set per session: no state is shared
between sessions. The anomaly models are NEVER run inside the stream (it would cost seconds per frame): a track whose route would be
`analyze` is reported as `eligible_not_run_in_stream`; every other track abstains with the routing policy's reason, and a part that is merely
detected is never reported as conforming (`conformity_claimed` is always false).
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import re
import secrets
import time
from asyncio import timeout, wait_for
from collections import OrderedDict, deque
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock
from time import monotonic, perf_counter

import numpy as np
from fastapi import WebSocket
from starlette.concurrency import run_in_threadpool
from starlette.websockets import WebSocketDisconnect
from vq360_jwt_contract import InvalidAccessToken, PrincipalType

from . import telemetry as telemetry_state
from .domain import VisionError
from .imaging import decode_png
from .routing import DEFAULT_POLICY, decide, framing_problem, route_image
from .tracking import DEFAULT_PARAMS, TRACKER_NAME, TRACKER_VERSION, ByteTracker

log = logging.getLogger("ms02.tracking")
if not log.handlers:  # uvicorn leaves the root logger at WARNING: the audit line of a closed session must still reach the service log
    _handler = logging.StreamHandler()
    _handler.setFormatter(logging.Formatter("%(asctime)s %(name)s %(message)s"))
    log.addHandler(_handler)
    log.setLevel(logging.INFO)
    log.propagate = False
MAX_FPS = 30.0  # per-session ceiling on ACCEPTED frames: the detector (about 70 ms) is the real limit, this only bounds a fast detector or a flood
MAX_FRAME_BYTES = 2 * 1024**2
SOURCES = frozenset({"webcam", "video_file", "simulation"})  # declared by the client: a label, not a proof
ORIGINS = {"simulation": "simulation", "webcam": "physical_unverified", "video_file": "physical_unverified"}
PRODUCT = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")
SCOPE = "experimental_not_qualified"
# Revocation (T3): MS07 only mints a token while the session is active, so a stream that must keep presenting a FRESH token ends within a bounded
# time of a revocation. The token must be renewed before REAUTH_MAX_S elapses, and a renewal token must be younger than REFRESH_MAX_AGE_S.
# DEP.3A T5: the worst case from a revocation to the end of the stream is REFRESH_MAX_AGE_S + REAUTH_MAX_S (a token minted just before the revocation
# is presented at the very end of its allowed age, then the deadline runs); it is validated below to stay under 10 s.
def _seconds(name: str, default: float) -> float:
    raw = os.environ.get(name)
    try:
        value = float(raw) if raw not in (None, "") else default
    except ValueError as error:
        raise RuntimeError(f"{name} must be a number of seconds") from error
    if not 0.2 <= value <= 600.0:
        raise RuntimeError(f"{name} must be between 0.2 and 600 seconds")
    return value


REAUTH_MAX_S = _seconds("MS02_REAUTH_MAX_S", 6.0)
REAUTH_HINT_S = _seconds("MS02_REAUTH_HINT_S", 3.0)
REFRESH_MAX_AGE_S = _seconds("MS02_REFRESH_MAX_AGE_S", 3.0)
REVOCATION_BOUND_S = 10.0
if REAUTH_HINT_S >= REAUTH_MAX_S:
    raise RuntimeError("MS02_REAUTH_HINT_S must be smaller than MS02_REAUTH_MAX_S")
if REFRESH_MAX_AGE_S + REAUTH_MAX_S >= REVOCATION_BOUND_S:
    raise RuntimeError("revocation bound (MS02_REFRESH_MAX_AGE_S + MS02_REAUTH_MAX_S) must stay under 10 s")
REGISTRY_MAX, REGISTRY_TTL_S, EVENT_CAP = 64, 3600.0, 2000
SPOOL_TTL_S, SPOOL_MAX_FILES = 24 * 3600.0, 500
_POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ms02-video-analysis")  # one anomaly analysis at a time, never on the stream's thread


def token_iat(token: str) -> float | None:
    """The `iat` claim of a token whose signature was ALREADY verified; None if unreadable."""
    try:
        payload = token.split(".")[1]
        return float(json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))["iat"])
    except (IndexError, ValueError, TypeError, KeyError, AttributeError):
        return None


def token_age(token: str) -> float:
    """Seconds since the token was issued; inf if unreadable."""
    iat = token_iat(token)
    return float("inf") if iat is None else max(0.0, time.time() - iat)


class SessionRegistry:
    """Closed session records waiting for MS01 (read with its service identity). Memory plus an optional durable SPOOL (one atomic JSON file per session,
    24 h, 500 files at most): a restart of MS02 no longer loses a session that was not persisted. Nothing here accepts a record from a client."""

    def __init__(self) -> None:
        self._items: OrderedDict[str, tuple[float, dict]] = OrderedDict()
        self._lock = Lock()
        self._spool: Path | None = None

    def configure(self, spool_dir) -> None:
        self._spool = Path(spool_dir) if spool_dir else None
        if self._spool is not None:
            self._spool.mkdir(parents=True, exist_ok=True)

    def _path(self, session_id: str) -> Path:
        return self._spool / f"{session_id}.json"  # session ids are 16 hex digits (validated by every caller)

    def _prune(self) -> None:
        files = sorted(self._spool.glob("*.json"), key=lambda f: f.stat().st_mtime)
        for f in files:
            if time.time() - f.stat().st_mtime > SPOOL_TTL_S:
                f.unlink(missing_ok=True)
        files = sorted(self._spool.glob("*.json"), key=lambda f: f.stat().st_mtime)
        for f in files[: max(0, len(files) - SPOOL_MAX_FILES)]:
            f.unlink(missing_ok=True)

    def put(self, record: dict) -> None:
        with self._lock:
            self._items[record["session_id"]] = (monotonic(), record)
            while len(self._items) > REGISTRY_MAX:
                self._items.popitem(last=False)
            if self._spool is not None:
                try:
                    target = self._path(record["session_id"])
                    temporary = target.with_suffix(".tmp")
                    temporary.write_text(json.dumps(record, sort_keys=True, separators=(",", ":"), allow_nan=False), encoding="utf-8")
                    temporary.replace(target)
                    self._prune()
                except OSError:
                    log.warning("video session spool write failed")  # the in-memory copy still serves MS01

    def _load(self, session_id: str) -> dict | None:
        if self._spool is None:
            return None
        try:
            path = self._path(session_id)
            if time.time() - path.stat().st_mtime > SPOOL_TTL_S:
                return None
            record = json.loads(path.read_text(encoding="utf-8"))
            body = {k: v for k, v in record.items() if k != "record_sha256"}
            ok = record.get("session_id") == session_id and hashlib.sha256(canonical(body).encode()).hexdigest() == record.get("record_sha256")
            return record if ok else None  # a spool file that does not hash to itself is ignored, never served
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return None

    def get(self, session_id: str) -> dict | None:
        with self._lock:
            for key in [k for k, (at, _) in self._items.items() if monotonic() - at > REGISTRY_TTL_S]:
                del self._items[key]
            item = self._items.get(session_id)
            return item[1] if item else self._load(session_id)

    def for_owner(self, owner: str) -> list[dict]:
        """Short summaries (no tracks, no events) of the closed sessions of ONE owner, memory and spool, newest first."""
        with self._lock:
            seen = {sid: rec for sid, (_, rec) in self._items.items()}
            if self._spool is not None:
                for f in self._spool.glob("*.json"):
                    if f.stem not in seen and re.fullmatch(r"[0-9a-f]{16}", f.stem) and (rec := self._load(f.stem)) is not None:
                        seen[f.stem] = rec
        rows = [{"session_id": r["session_id"], "ended_at": r["ended_at"], "origin": r["origin"], "end_reason": r["end_reason"], "frames_processed": r["frames_processed"],
                 "unique_tracks": r["counts"]["unique_tracks_confirmed"], "record_sha256": r["record_sha256"]} for r in seen.values() if r.get("owner") == owner]
        return sorted(rows, key=lambda r: r["ended_at"], reverse=True)[:50]


REGISTRY = SessionRegistry()


def canonical(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


class TrackingSession:
    def __init__(self, detector, catalogue: dict, declared_product: str | None, line: tuple[str, float] | None, source: str, *, owner: str = "", auth_session: str = "",
                 vision=None, analyze: bool = False, config=None) -> None:
        self.id = secrets.token_hex(8)
        self.detector, self.catalogue, self.declared_product, self.source = detector, catalogue, declared_product, source
        self.owner, self.auth_session, self.vision, self.analyze_enabled, self.config = owner, auth_session, vision, bool(analyze and vision is not None and declared_product), config
        self.tracker = ByteTracker(line=line)
        self.frames = self.dropped = self.refreshes = 0
        self.chain = hashlib.sha256(f"vq360-tracking-session:{self.id}".encode()).hexdigest()
        self.started = monotonic()
        self.started_at = datetime.now(UTC).isoformat(timespec="seconds")
        self.last_accepted = 0.0
        self.recent: deque[float] = deque(maxlen=30)  # timestamps of processed frames, for the rolling server FPS
        self.track_info: dict[int, dict] = {}
        self.events: list[dict] = []
        self.events_overflow = 0
        self.analysis: dict[int, dict] = {}  # one entry per track id, EVER: a track is analysed at most once
        self.waiting: dict[int, str] = {}
        self._lock = Lock()

    def header(self) -> dict:
        return {"session_id": self.id, "tracker": {"name": TRACKER_NAME, "version": TRACKER_VERSION, "params": DEFAULT_PARAMS}, "detector": {k: v for k, v in self.detector.info().items() if k in ("status", "promoted", "weights_sha256")},
                "policy_version": DEFAULT_POLICY["version"], "scope": SCOPE, "conformity_claimed": False, "source_declared": self.source, "origin": ORIGINS[self.source], "max_fps": MAX_FPS,
                "analysis": {"enabled": self.analyze_enabled, "declared_product": self.declared_product, "mode": "once_per_track_async_whole_frame"},
                "reauth": {"max_s": REAUTH_MAX_S, "hint_s": REAUTH_HINT_S, "refresh_max_age_s": REFRESH_MAX_AGE_S}}

    # ---------------------------------------------------------------- asynchronous anomaly analysis (T4)
    def _analyse(self, track_id: int, data: bytes, detections: list[dict], label: str, box: tuple, frame_index: int) -> None:
        try:
            image = decode_png(data, self.config).convert("RGB")
            routed = route_image(image, detections, declared_product=self.declared_product, catalogue=self.catalogue,
                                 analyze=lambda product, crop: self.vision.analyze(product, crop, False))
            item = next(i for i in routed["items"] if i["label"] == label and tuple(i["bbox_xyxy"]) == box)
            result = {"status": "failed" if item.get("reason") == "analysis_failed" else "done", "frame_index": frame_index, "outcome": item["outcome"], "error": item.get("error"), "reason": item.get("reason"), "model_decision": item.get("model_decision"), "raw_score": item.get("raw_score"),
                      "image_threshold": item.get("image_threshold"), "qualification": item.get("qualification"), "model_version": item.get("model_version"), "registry_version": item.get("registry_version"),
                      "conformity_claimed": False}
        except Exception as error:  # noqa: BLE001 - a failing analysis abstains, it never guesses
            result = {"status": "failed", "frame_index": frame_index, "error": type(error).__name__, "outcome": "abstained", "conformity_claimed": False}
        with self._lock:
            self.analysis[track_id] = result

    def _schedule_analysis(self, image, data: bytes, tracks: list[dict]) -> None:
        visible = [t for t in tracks if t["state"] == "visible"]
        detections = [{"label": t["label"], "confidence": t["confidence"], "bbox_xyxy": tuple(t["bbox_xyxy"])} for t in visible]
        for t in visible:
            with self._lock:
                if t["route"]["action"] != "analyze" or t["id"] in self.analysis or any(a["status"] == "pending" for a in self.analysis.values()):
                    continue
                problem = framing_problem(image, tuple(t["bbox_xyxy"]), detections, DEFAULT_POLICY)
                if problem:  # transient (another part in view, part too small): look again on a later frame, nothing is submitted
                    self.waiting[t["id"]] = problem
                    continue
                self.analysis[t["id"]] = {"status": "pending", "frame_index": self.frames}  # claimed BEFORE submission: never repeated
            _POOL.submit(self._analyse, t["id"], bytes(data), detections, t["label"], tuple(t["bbox_xyxy"]), self.frames)

    def process(self, data: bytes, config) -> dict:
        started = perf_counter()
        image = decode_png(data, config).convert("RGB")
        rgb = np.asarray(image)
        t_decode = perf_counter()
        found = self.detector.detect(rgb, float(DEFAULT_PARAMS["low_threshold"]))
        t_detect = perf_counter()
        out = self.tracker.update([{"label": d.label, "confidence": d.confidence, "bbox_xyxy": d.bbox_xyxy} for d in found], rgb.shape[:2])
        t_track = perf_counter()
        self.frames += 1
        self.config = self.config or config
        tracks = []
        for tr in out["tracks"]:
            route = decide(tr["label"], tr["confidence"], tuple(tr["bbox_xyxy"]), declared_product=self.declared_product, catalogue=self.catalogue)
            tr = {**tr, "route": {"action": route.action, "product": route.product, "reason": route.reason}, "outcome": "eligible_not_run_in_stream" if route.action == "analyze" else "abstained"}
            tracks.append(tr)
        if self.analyze_enabled:
            self._schedule_analysis(image, data, tracks)
        for tr in tracks:
            with self._lock:
                result = self.analysis.get(tr["id"])
            if result is not None:
                tr["analysis"] = result
                tr["outcome"] = "analysis_pending" if result["status"] == "pending" else result["outcome"]
            else:
                tr["analysis"] = {"status": "waiting", "reason": self.waiting[tr["id"]]} if tr["id"] in self.waiting else {"status": "not_requested"}
            info = self.track_info.setdefault(tr["id"], {"id": tr["id"], "first_frame": self.frames, "visible_frames": 0, "max_confidence": 0.0, "reasons": {}})
            info.update(last_frame=self.frames, label=tr["label"], route_reason=tr["route"]["reason"], outcome=tr["outcome"], product=tr["route"]["product"])
            info["max_confidence"] = max(info["max_confidence"], tr["confidence"])
            info["visible_frames"] += 1 if tr["state"] == "visible" else 0
            info["reasons"][tr["route"]["reason"]] = info["reasons"].get(tr["route"]["reason"], 0) + 1
        for event in out["events"]:
            if len(self.events) < EVENT_CAP:
                self.events.append({**event, "seq": len(self.events) + 1})
            else:
                self.events_overflow += 1
        now = monotonic()
        self.recent.append(now)
        fps = (len(self.recent) - 1) / (self.recent[-1] - self.recent[0]) if len(self.recent) > 1 and self.recent[-1] > self.recent[0] else 0.0
        frame_sha = hashlib.sha256(data).hexdigest()
        digest = json.dumps([[t["id"], t["label"], [round(v, 1) for v in t["bbox_xyxy"]], t["outcome"]] for t in tracks], separators=(",", ":"))
        self.chain = hashlib.sha256(f"{self.chain}|{self.frames}|{frame_sha}|{digest}".encode()).hexdigest()
        done = perf_counter()
        return {"status": "tracking", "session_id": self.id, "frame_index": self.frames, "width": image.width, "height": image.height, "tracks": tracks, "events": out["events"], "counts": self.tracker.counts(),
                "timing_ms": {"decode": round((t_decode - started) * 1000, 2), "detect": round((t_detect - t_decode) * 1000, 2), "track": round((t_track - t_detect) * 1000, 2), "total": round((done - started) * 1000, 2)},
                "server_fps": round(fps, 2), "dropped_frames": self.dropped, "trace": {"frame_sha256": frame_sha, "chain": self.chain}, "conformity_claimed": False, "scope": SCOPE}

    def summary(self) -> dict:
        return {"status": "summary", "session_id": self.id, "frames_processed": self.frames, "frames_dropped": self.dropped, "duration_s": round(monotonic() - self.started, 2), "counts": self.tracker.counts(),
                "chain_head": self.chain, "chain_length": self.frames, "source_declared": self.source, "origin": ORIGINS[self.source], "detector_sha256": self.detector.info()["weights_sha256"],
                "tracker": f"{TRACKER_NAME}/{TRACKER_VERSION}", "policy_version": DEFAULT_POLICY["version"], "conformity_claimed": False, "scope": SCOPE}

    def record(self, end_reason: str) -> dict:
        """The final, canonical record of the session (what MS01 persists): confirmed tracks, events, abstentions, analyses and provenance. No image is kept."""
        with self._lock:
            analysis = dict(self.analysis)
        tracks = []
        for tid in sorted(self.tracker.ever_confirmed):
            info = self.track_info.get(tid, {})
            result = analysis.get(tid)
            tracks.append({"id": tid, "label_at_confirmation": self.tracker.ever_confirmed[tid], "label_final": info.get("label", self.tracker.ever_confirmed[tid]), "first_frame": info.get("first_frame"),
                           "last_frame": info.get("last_frame"), "visible_frames": info.get("visible_frames", 0), "max_confidence": round(info.get("max_confidence", 0.0), 4), "route_reason": info.get("route_reason"),
                           "route_reasons": info.get("reasons", {}), "product": info.get("product"),
                           "outcome": result["outcome"] if result and result["status"] in ("done", "failed") else info.get("outcome", "abstained"),
                           "analysis": (result if result and result["status"] != "pending" else ({"status": "unfinished"} if result else {"status": "not_requested"}))})
        abstentions: dict[str, int] = {}
        for t in tracks:
            if t["outcome"] == "abstained":
                abstentions[t["route_reason"] or "unknown"] = abstentions.get(t["route_reason"] or "unknown", 0) + 1
        counts = self.tracker.counts()
        body = {"record_version": 1, "session_id": self.id, "owner": self.owner, "auth_session": self.auth_session or None, "origin": ORIGINS[self.source], "source_declared": self.source,
                "declared_product": self.declared_product, "started_at": self.started_at, "ended_at": datetime.now(UTC).isoformat(timespec="seconds"), "end_reason": end_reason,
                "frames_processed": self.frames, "frames_dropped": self.dropped, "chain_head": self.chain, "chain_length": self.frames, "counts": counts, "tracks": tracks, "events": self.events,
                "events_truncated": self.events_overflow, "abstentions": abstentions, "analyses": {"enabled": self.analyze_enabled, "done": sum(1 for r in analysis.values() if r["status"] == "done"),
                                                                                       "failed": sum(1 for r in analysis.values() if r["status"] == "failed"), "unfinished": sum(1 for r in analysis.values() if r["status"] == "pending")},
                "provenance": {"detector_sha256": self.detector.info()["weights_sha256"], "detector_status": self.detector.info()["status"], "tracker": f"{TRACKER_NAME}/{TRACKER_VERSION}", "tracker_params": DEFAULT_PARAMS,
                               "policy_version": DEFAULT_POLICY["version"], "reauth_refreshes": self.refreshes, "reauth_max_s": REAUTH_MAX_S, "images_kept": False},
                "conformity_claimed": False, "scope": SCOPE}
        return {**body, "record_sha256": hashlib.sha256(canonical(body).encode()).hexdigest()}


class Handshake:
    def __init__(self, token, declared, line, source, analyze):
        self.token, self.declared, self.line, self.source, self.analyze = token, declared, line, source, analyze


def parse_handshake(raw: str) -> Handshake:
    data = json.loads(raw)
    token = data["token"]
    declared = data.get("declared_product")
    line = data.get("line")
    source = data.get("source", "webcam")
    analyze = data.get("analyze", False)
    if (not isinstance(token, str) or (declared is not None and not (isinstance(declared, str) and PRODUCT.match(declared))) or source not in SOURCES or not isinstance(analyze, bool)
            or (analyze and declared is None)):
        raise ValueError("invalid handshake")
    parsed = None
    if line is not None:
        if line.get("axis") not in ("x", "y") or not isinstance(line.get("fraction"), int | float) or not 0.05 <= line["fraction"] <= 0.95:
            raise ValueError("invalid line")
        parsed = (line["axis"], float(line["fraction"]))
    return Handshake(token, declared, parsed, source, analyze)


async def stream_tracking(socket: WebSocket, config, tokens, active, streams, detector) -> None:
    if socket.headers.get("origin") not in config.live_origins:
        await socket.close(code=4403)
        return
    if not streams.acquire(blocking=False):
        # The origin is allowed: the refusal is explained to the portal instead of a bare close.
        await socket.accept()
        await socket.send_json({"status": "error", "code": "stream_capacity_reached"})
        await socket.close(code=4403)
        return
    session: TrackingSession | None = None
    end_reason = "disconnect"
    try:
        await socket.accept()
        async with timeout(5):
            handshake = await socket.receive_text()
        if len(handshake) > 8192:
            await socket.close(code=4401)
            return
        hs = parse_handshake(handshake)
        token = hs.token
        principal = await run_in_threadpool(tokens.verify, token)
        if principal.kind != PrincipalType.USER or "inspections:create" not in principal.permissions:
            await socket.close(code=4403)
            return
        vision = socket.app.state.vision
        session = TrackingSession(detector, {m["product"]: m for m in vision.catalogue()}, hs.declared, hs.line, hs.source, owner=str(principal.subject),
                                  auth_session=str(principal.session_id or ""), vision=vision, analyze=hs.analyze, config=config)
        deadline, hinted, current_iat = monotonic() + REAUTH_MAX_S, False, token_iat(token) or 0.0
        await socket.send_json({"status": "ready", **session.header()})
        queued = None
        while True:
            if queued is not None:
                message, queued = queued, None
            else:
                try:
                    async with timeout(max(0.05, min(30.0, deadline - monotonic()))):
                        message = await socket.receive()
                except TimeoutError:
                    if monotonic() >= deadline:  # a silent client past its renewal deadline: fail closed
                        end_reason = "reauth_overdue"
                        await socket.close(code=4401)
                        return
                    raise
            if message["type"] == "websocket.disconnect":
                break
            if monotonic() >= deadline:  # the token was not renewed in time: fail closed (MS07 mints no token for a revoked session)
                end_reason = "reauth_overdue"
                await socket.close(code=4401)
                return
            if not hinted and deadline - monotonic() < REAUTH_MAX_S - REAUTH_HINT_S:
                hinted = True
                await socket.send_json({"status": "reauth_requested", "within_s": round(deadline - monotonic(), 1)})
            if message.get("text") is not None:
                command = json.loads(message["text"])
                if command.get("action") == "end":
                    end_reason = "client_end"
                    await socket.send_json(session.summary())
                    await socket.close(code=1000)
                    return
                if command.get("action") == "refresh" and isinstance(command.get("token"), str):
                    fresh = await run_in_threadpool(tokens.verify, command["token"])
                    if (fresh.kind != PrincipalType.USER or "inspections:create" not in fresh.permissions or fresh.subject != principal.subject
                            or fresh.session_id != principal.session_id):
                        end_reason = "reauth_identity_mismatch"
                        await socket.close(code=4403)
                        return
                    fresh_iat = token_iat(command["token"])
                    if fresh_iat is None or fresh_iat <= current_iat or token_age(command["token"]) > REFRESH_MAX_AGE_S:
                        # not NEWER than the current token (a recycled token proves nothing about the session) or too old: MS07 minted nothing new
                        await socket.send_json({"status": "error", "code": "stale_token"})
                        continue
                    token, deadline, hinted, current_iat = command["token"], monotonic() + REAUTH_MAX_S, False, fresh_iat
                    session.refreshes += 1
                    await socket.send_json({"status": "reauth_ok", "deadline_s": REAUTH_MAX_S})
                    continue
                await socket.close(code=1003)
                return
            frame = message.get("bytes") or b""
            if not frame or len(frame) > min(config.max_bytes, MAX_FRAME_BYTES):
                await socket.close(code=1009)
                return
            await run_in_threadpool(tokens.verify, token)  # an expired token ends the stream (a renewed one replaces it)
            now = monotonic()
            if now - session.last_accepted < 1.0 / MAX_FPS:
                session.dropped += 1
                await socket.send_json({"status": "dropped", "reason": "rate_limited", "dropped_frames": session.dropped})
                continue
            if not active.acquire(blocking=False):
                session.dropped += 1
                await socket.send_json({"status": "error", "code": "analysis_capacity_reached", "dropped_frames": session.dropped})
                continue
            session.last_accepted = now
            try:
                result = await run_in_threadpool(session.process, frame, config)
            except VisionError as exc:
                result = {"status": "error", "code": exc.code}
            finally:
                active.release()
            await socket.send_json(result)
            # Overload shedding: a client that pipelines frames while one is being analysed only ever gets the NEWEST one analysed. Frames already
            # waiting in the transport are stale (the scene moved on): they are dropped and reported, never queued behind the detector.
            while True:
                try:
                    waiting = await wait_for(socket.receive(), 0.002)
                except TimeoutError:
                    break
                if waiting.get("bytes") is not None and queued is not None and queued.get("bytes") is not None:
                    session.dropped += 1
                    await socket.send_json({"status": "dropped", "reason": "stale_frame", "dropped_frames": session.dropped})
                queued = waiting
                if waiting["type"] == "websocket.disconnect" or waiting.get("text") is not None:
                    break
    except WebSocketDisconnect:
        pass
    except InvalidAccessToken:
        end_reason = "token_rejected"
        await socket.close(code=4401)
    except (TimeoutError, ValueError, KeyError, TypeError, AttributeError, RecursionError, json.JSONDecodeError):
        end_reason = "protocol_error"
        await socket.close(code=1003)
    finally:
        if session is not None:  # the audit line carries counts and the chain head, never the token or any image; the record waits for MS01
            record = session.record(end_reason)
            REGISTRY.put(record)
            if telemetry_state.CURRENT is not None:
                telemetry_state.CURRENT.video_closed(record)
            log.info("tracking_session_closed %s", json.dumps({**session.summary(), "end_reason": end_reason}, separators=(",", ":")))
        streams.release()
