# ruff: noqa: E501
"""Multi-object tracking (ByteTrack association scheme) in plain NumPy/SciPy - exploratory, never a conformity signal.

ByteTrack (Zhang et al., ECCV 2022, https://arxiv.org/abs/2110.06864; reference code MIT, (c) 2021 Yifu Zhang) associates EVERY detection box:
high-score boxes first (IoU, Hungarian assignment), then the still-unmatched tracks with the LOW-score boxes, which recovers occluded objects
instead of discarding them. This module is an ORIGINAL implementation of that published scheme: the constant-velocity Kalman filter is the
textbook linear model, and neither the Ultralytics tracker (AGPL-3.0) nor the GPL-3.0 DeepSORT filter code is imported or copied. The service
therefore keeps its Apache-2.0 / MIT footprint (`numpy`, `scipy`).

What it guarantees, and what it does not:
  * a track is *confirmed* only after `min_hits` matches, so one-frame flickers never create an object or a count;
  * an identifier is never reused inside a session and is never shared between sessions (one `ByteTracker` per WebSocket session);
  * an occlusion shorter than `track_buffer` frames keeps the same identifier (the Kalman prediction keeps the track alive);
  * a part that leaves and re-enters the field of view, or an occlusion longer than the buffer, gets a NEW identifier: the count is of
    unique *tracks*, not of unique physical parts. No appearance re-identification is attempted.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
from scipy.optimize import linear_sum_assignment

TRACKER_NAME = "bytetrack-numpy"
TRACKER_VERSION = "1"
DEFAULT_PARAMS: dict[str, float | int] = {
    "high_threshold": 0.5,  # boxes at or above this score take part in the first association
    "low_threshold": 0.1,  # boxes between low and high only rescue existing tracks (second association)
    "new_track_threshold": 0.6,  # a new track starts only from a confident box
    "match_iou": 0.2,  # first association accepts IoU >= 0.2 (cost 1 - IoU <= 0.8, as in ByteTrack)
    "low_match_iou": 0.5,  # second association needs IoU >= 0.5
    "track_buffer": 30,  # frames a lost track survives (occlusion tolerance)
    "min_hits": 3,  # matches before a track is confirmed (and counted)
    "edge_margin": 0.02,  # a box within this fraction of the border when it disappears is an "exit"
    "label_decay": 0.95,
    "duplicate_iou": 0.7,  # a confident box overlapping a live track this much is a duplicate detection, not a new part
}


class KalmanXYAH:
    """Constant-velocity Kalman filter on (centre x, centre y, aspect ratio w/h, height) with a velocity per component."""

    def __init__(self) -> None:
        self.wp, self.wv = 1.0 / 20, 1.0 / 160
        self.motion = np.eye(8)
        for i in range(4):
            self.motion[i, 4 + i] = 1.0
        self.observe = np.eye(4, 8)

    def initiate(self, z: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        h = z[3]
        std = [2 * self.wp * h, 2 * self.wp * h, 1e-2, 2 * self.wp * h, 10 * self.wv * h, 10 * self.wv * h, 1e-5, 10 * self.wv * h]
        return np.concatenate([z, np.zeros(4)]), np.diag(np.square(std))

    def predict(self, mean: np.ndarray, cov: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        h = mean[3]
        q = np.diag(np.square([self.wp * h, self.wp * h, 1e-2, self.wp * h, self.wv * h, self.wv * h, 1e-5, self.wv * h]))
        return self.motion @ mean, self.motion @ cov @ self.motion.T + q

    def update(self, mean: np.ndarray, cov: np.ndarray, z: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        h = mean[3]
        r = np.diag(np.square([self.wp * h, self.wp * h, 1e-1, self.wp * h]))
        s = self.observe @ cov @ self.observe.T + r
        gain = cov @ self.observe.T @ np.linalg.inv(s)
        return mean + gain @ (z - self.observe @ mean), (np.eye(8) - gain @ self.observe) @ cov


def xyxy_to_xyah(box: np.ndarray) -> np.ndarray:
    w, h = max(box[2] - box[0], 1e-6), max(box[3] - box[1], 1e-6)
    return np.array([box[0] + w / 2, box[1] + h / 2, w / h, h])


def xyah_to_xyxy(z: np.ndarray) -> np.ndarray:
    h = max(z[3], 1e-6)
    w = z[2] * h
    return np.array([z[0] - w / 2, z[1] - h / 2, z[0] + w / 2, z[1] + h / 2])


def iou_matrix(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    if not len(a) or not len(b):
        return np.zeros((len(a), len(b)))
    x1 = np.maximum(a[:, None, 0], b[None, :, 0])
    y1 = np.maximum(a[:, None, 1], b[None, :, 1])
    x2 = np.minimum(a[:, None, 2], b[None, :, 2])
    y2 = np.minimum(a[:, None, 3], b[None, :, 3])
    inter = np.clip(x2 - x1, 0, None) * np.clip(y2 - y1, 0, None)
    area_a = (a[:, 2] - a[:, 0]) * (a[:, 3] - a[:, 1])
    area_b = (b[:, 2] - b[:, 0]) * (b[:, 3] - b[:, 1])
    return inter / np.maximum(area_a[:, None] + area_b[None, :] - inter, 1e-9)


def assign(tracks: list[Track], boxes: np.ndarray, min_iou: float) -> tuple[list[tuple[int, int]], list[int], list[int]]:
    """Hungarian assignment on 1 - IoU; pairs below `min_iou` are rejected. Returns (matches, unmatched track idx, unmatched box idx)."""
    if not tracks or not len(boxes):
        return [], list(range(len(tracks))), list(range(len(boxes)))
    iou = iou_matrix(np.array([t.box() for t in tracks]), boxes)
    rows, cols = linear_sum_assignment(1.0 - iou)
    matches = [(int(r), int(c)) for r, c in zip(rows, cols, strict=True) if iou[r, c] >= min_iou]
    done_r, done_c = {r for r, _ in matches}, {c for _, c in matches}
    return matches, [i for i in range(len(tracks)) if i not in done_r], [j for j in range(len(boxes)) if j not in done_c]


@dataclass
class Track:
    track_id: int
    mean: np.ndarray
    cov: np.ndarray
    label: str
    score: float
    start_frame: int
    last_frame: int
    hits: int = 1
    state: str = "tentative"  # tentative | confirmed | lost
    votes: dict[str, float] = field(default_factory=dict)
    label_switches: int = 0
    confirmed_frame: int | None = None
    counted_label: str | None = None  # class at the moment of confirmation (the count is made once, then kept)
    last_box: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)  # last OBSERVED box (the Kalman box drifts while occluded)
    side: int = 0  # side of the counting line at the last confirmed frame: -1, 0 (unknown) or 1
    crossed: bool = False

    def box(self) -> np.ndarray:
        return xyah_to_xyxy(self.mean[:4])

    def vote(self, label: str, score: float, decay: float) -> None:
        self.votes = {k: v * decay for k, v in self.votes.items()}
        self.votes[label] = self.votes.get(label, 0.0) + score
        best = max(self.votes, key=lambda k: self.votes[k])
        if best != self.label:
            self.label_switches += 1
            self.label = best


class ByteTracker:
    """One instance per session. `update(detections, shape)` returns the confirmed tracks and the events of the frame."""

    def __init__(self, params: dict[str, float | int] | None = None, line: tuple[str, float] | None = None) -> None:
        self.p = {**DEFAULT_PARAMS, **(params or {})}
        self.kalman = KalmanXYAH()
        self.tracks: list[Track] = []
        self.frame = 0
        self._next_id = 1
        self.line = line  # ("y"|"x", fraction of the frame): optional virtual counting line
        self.ever_confirmed: dict[int, str] = {}  # id -> class at confirmation (unique tracks, never decremented)
        self.line_counts = {"positive": 0, "negative": 0}
        self.exits = 0

    # ------------------------------------------------------------------ helpers
    def _predict(self) -> None:
        for t in self.tracks:
            t.mean, t.cov = self.kalman.predict(t.mean, t.cov)

    def _matched(self, t: Track, box: np.ndarray, label: str, score: float) -> None:
        t.mean, t.cov = self.kalman.update(t.mean, t.cov, xyxy_to_xyah(box))
        t.last_frame, t.score, t.hits = self.frame, score, t.hits + 1
        t.last_box = (float(box[0]), float(box[1]), float(box[2]), float(box[3]))
        t.vote(label, score, self.p["label_decay"])
        if t.state == "lost":
            t.state = "confirmed"

    def _near_edge(self, box: np.ndarray, shape: tuple[int, int]) -> bool:
        m = self.p["edge_margin"]
        h, w = shape
        return box[0] <= m * w or box[1] <= m * h or box[2] >= (1 - m) * w or box[3] >= (1 - m) * h

    def _side(self, box: np.ndarray, shape: tuple[int, int]) -> int:
        if self.line is None:
            return 0
        axis, fraction = self.line
        h, w = shape
        centre = (box[1] + box[3]) / 2 / h if axis == "y" else (box[0] + box[2]) / 2 / w
        gap = centre - fraction
        return 0 if abs(gap) < 0.01 else (1 if gap > 0 else -1)  # 1 % hysteresis band around the line

    # ------------------------------------------------------------------ one frame
    def update(self, detections: list[dict], shape: tuple[int, int]) -> dict:
        """detections: [{"label", "confidence", "bbox_xyxy"}]; shape: (height, width). Returns {"tracks", "events"}."""
        self.frame += 1
        events: list[dict] = []
        boxes = np.array([d["bbox_xyxy"] for d in detections], dtype=float).reshape(-1, 4)
        scores = np.array([d["confidence"] for d in detections], dtype=float)
        high = [i for i in range(len(detections)) if scores[i] >= self.p["high_threshold"]]
        low = [i for i in range(len(detections)) if self.p["low_threshold"] <= scores[i] < self.p["high_threshold"]]
        self._predict()
        pool = [t for t in self.tracks if t.state in ("confirmed", "lost", "tentative")]

        # 1) high-score boxes against every live track
        m1, un_t1, un_h = assign(pool, boxes[high], self.p["match_iou"])
        for ti, hi in m1:
            self._matched(pool[ti], boxes[high[hi]], detections[high[hi]]["label"], scores[high[hi]])
        # 2) low-score boxes rescue the still-unmatched TRACKED (not lost, not tentative) tracks
        rest = [pool[i] for i in un_t1 if pool[i].state == "confirmed"]
        m2, un_t2, _ = assign(rest, boxes[low], self.p["low_match_iou"])
        for ti, li in m2:
            self._matched(rest[ti], boxes[low[li]], detections[low[li]]["label"], scores[low[li]])
        matched_ids = {pool[ti].track_id for ti, _ in m1} | {rest[ti].track_id for ti, _ in m2}
        # unmatched tracks: tentative ones die at once, confirmed ones become lost (occluded)
        for t in pool:
            if t.track_id in matched_ids:
                continue
            if t.state == "tentative":
                t.state = "removed"
            elif t.state == "confirmed":
                t.state = "lost"
        # 3) new tracks only from confident, unmatched high-score boxes
        for hi in un_h:
            i = high[hi]
            if scores[i] >= self.p["new_track_threshold"]:
                live_boxes = np.array([t.box() for t in self.tracks]).reshape(-1, 4)
                if len(live_boxes) and iou_matrix(boxes[i : i + 1], live_boxes).max() >= self.p["duplicate_iou"]:
                    continue  # duplicate of a part already tracked: never a second id (no double count)
                mean, cov = self.kalman.initiate(xyxy_to_xyah(boxes[i]))
                t = Track(self._next_id, mean, cov, detections[i]["label"], float(scores[i]), self.frame, self.frame, last_box=tuple(float(v) for v in boxes[i]))
                t.vote(detections[i]["label"], float(scores[i]), self.p["label_decay"])
                self._next_id += 1
                self.tracks.append(t)
        # confirmation, line crossing, expiry
        for t in self.tracks:
            if t.state == "tentative" and t.hits >= self.p["min_hits"]:
                t.state, t.confirmed_frame, t.counted_label = "confirmed", self.frame, t.label
                self.ever_confirmed[t.track_id] = t.label
                events.append({"type": "enter", "id": t.track_id, "label": t.label, "frame": self.frame})
            if t.state == "confirmed" and t.last_frame == self.frame and self.line is not None:
                side = self._side(t.box(), shape)
                if side and t.side and side != t.side and not t.crossed:
                    t.crossed = True
                    self.line_counts["positive" if side > 0 else "negative"] += 1
                    events.append({"type": "line_crossing", "id": t.track_id, "label": t.label, "direction": "positive" if side > 0 else "negative", "frame": self.frame})
                if side:
                    t.side = side
        kept: list[Track] = []
        for t in self.tracks:
            expired = t.state == "lost" and self.frame - t.last_frame > self.p["track_buffer"]
            if t.state == "removed" or expired:
                if t.confirmed_frame is not None:
                    reason = "left_frame" if self._near_edge(np.array(t.last_box), shape) else "lost_timeout"
                    self.exits += 1
                    events.append({"type": "exit", "id": t.track_id, "label": t.label, "frame": self.frame, "reason": reason})
                continue
            kept.append(t)
        self.tracks = kept
        out = [self._export(t, shape) for t in self.tracks if t.state in ("confirmed", "lost") and t.confirmed_frame is not None]
        return {"tracks": out, "events": events}

    def _export(self, t: Track, shape: tuple[int, int]) -> dict:
        h, w = shape
        box = t.box()
        clipped = [float(np.clip(box[0], 0, w)), float(np.clip(box[1], 0, h)), float(np.clip(box[2], 0, w)), float(np.clip(box[3], 0, h))]
        return {"id": t.track_id, "label": t.label, "confidence": round(t.score, 4), "bbox_xyxy": clipped, "state": "visible" if t.state == "confirmed" else "occluded_predicted",
                "age": self.frame - t.start_frame + 1, "hits": t.hits, "frames_since_seen": self.frame - t.last_frame, "label_switches": t.label_switches}

    def counts(self) -> dict:
        by_class: dict[str, int] = {}
        for label in self.ever_confirmed.values():
            by_class[label] = by_class.get(label, 0) + 1
        visible = sum(1 for t in self.tracks if t.state == "confirmed" and t.confirmed_frame is not None)
        lost = sum(1 for t in self.tracks if t.state == "lost")
        return {"unique_tracks_confirmed": len(self.ever_confirmed), "by_class_at_confirmation": by_class, "visible": visible, "occluded": lost, "exits": self.exits,
                "line_crossings": dict(self.line_counts) if self.line else None,
                "note": "unique tracks, not unique physical parts: a part that re-enters, or an occlusion longer than the buffer, gets a new id"}


def finite_box(box: list[float]) -> bool:
    return len(box) == 4 and all(isinstance(v, int | float) and math.isfinite(v) for v in box)
