# ruff: noqa: E501
"""ByteTrack-style tracker: identifiers, occlusions, entries/exits, counting without duplicates (synthetic, deterministic scenarios)."""
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / "src")]
import numpy as np  # noqa: E402

from ms02_vision.tracking import ByteTracker, iou_matrix  # noqa: E402

SHAPE = (480, 640)  # (height, width)


def det(x, y, w=80, h=60, score=0.9, label="Bolt"):
    return {"label": label, "confidence": score, "bbox_xyxy": (x, y, x + w, y + h)}


def run(frames, **kwargs):
    tracker = ByteTracker(**kwargs)
    history = [tracker.update(f, SHAPE) for f in frames]
    return tracker, history


def ids(out):
    return sorted(t["id"] for t in out["tracks"])


def test_single_object_keeps_one_id_and_is_counted_once():
    tracker, hist = run([[det(100 + 5 * i, 200)] for i in range(40)])
    assert tracker.counts()["unique_tracks_confirmed"] == 1
    assert {i for h in hist for i in ids(h)} == {1}
    assert not hist[0]["tracks"] and not hist[1]["tracks"] and ids(hist[2]) == [1]  # confirmed on the 3rd frame (min_hits)
    assert [e["type"] for h in hist for e in h["events"]] == ["enter"]


def test_flicker_never_creates_a_track_or_a_count():
    frames = [[] for _ in range(20)]
    frames[5], frames[6] = [det(300, 300)], [det(302, 300)]  # two frames only: below min_hits
    frames[12] = [det(50, 50, score=0.55)]  # below the new-track score
    tracker, hist = run(frames)
    assert tracker.counts()["unique_tracks_confirmed"] == 0 and all(not h["tracks"] for h in hist)


def test_short_occlusion_keeps_the_same_id_and_long_occlusion_gets_a_new_one():
    base = [[det(100 + 4 * i, 200)] for i in range(10)]
    short = base + [[] for _ in range(12)] + [[det(100 + 4 * 22, 200)] for _ in range(6)]
    tracker, hist = run(short)
    assert tracker.counts()["unique_tracks_confirmed"] == 1 and {i for h in hist for i in ids(h)} == {1}
    assert any(t["state"] == "occluded_predicted" for h in hist for t in h["tracks"])  # kept alive by the Kalman prediction
    long_gap = base + [[] for _ in range(40)] + [[det(100, 200)] for _ in range(6)]
    tracker, hist = run(long_gap)
    assert tracker.counts()["unique_tracks_confirmed"] == 2  # documented limit: the count is of tracks, not of physical parts
    assert [e["reason"] for h in hist for e in h["events"] if e["type"] == "exit"] == ["lost_timeout"]


def test_low_score_boxes_rescue_a_track_instead_of_losing_it():
    frames = [[det(100 + 4 * i, 200, score=0.9)] for i in range(8)] + [[det(132 + 4 * i, 200, score=0.3)] for i in range(6)] + [[det(156 + 4 * i, 200, score=0.9)] for i in range(6)]
    tracker, hist = run(frames)
    assert tracker.counts()["unique_tracks_confirmed"] == 1 and all(t["state"] == "visible" for h in hist[8:14] for t in h["tracks"])


def test_two_objects_pass_each_other_without_swapping_identities():
    frames = []
    for i in range(40):
        frames.append([det(60 + 10 * i, 100, w=90, h=70, label="Bolt"), det(440 - 10 * i, 300, w=50, h=40, label="Nut")])
    tracker, hist = run(frames)
    assert tracker.counts()["unique_tracks_confirmed"] == 2
    labels = {}
    for h in hist:
        for t in h["tracks"]:
            labels.setdefault(t["id"], set()).add(t["label"])
    assert all(len(v) == 1 for v in labels.values())


def test_entries_and_exits_with_their_reason():
    # a part walks off the right border, then the scene stays empty until its lost track expires
    tracker, hist = run([[det(560 + 10 * i, 100, w=60)] for i in range(10)] + [[] for _ in range(35)])
    ev = [e for h in hist for e in h["events"]]
    assert [e["type"] for e in ev] == ["enter", "exit"] and ev[1]["reason"] == "left_frame"
    assert tracker.counts()["exits"] == 1


def test_duplicate_detections_of_one_part_never_make_two_ids():
    frames = [[det(100, 100), det(104, 102, score=0.8)] for _ in range(15)]
    tracker, _ = run(frames)
    assert tracker.counts()["unique_tracks_confirmed"] == 1


def test_line_crossing_counts_each_track_once_even_with_jitter():
    frames = []
    for i in range(30):
        y = 100 + 8 * i + (6 if i % 2 else 0)  # moves down through y = 240 (50 %), with jitter
        frames.append([det(300, y, w=60, h=50)])
    tracker, hist = run(frames, line=("y", 0.5))
    assert tracker.counts()["line_crossings"] == {"positive": 1, "negative": 0}
    back = frames + [[det(300, 340 - 8 * i, w=60, h=50)] for i in range(30)]  # then comes back: a track is counted once
    tracker, _ = run(back, line=("y", 0.5))
    assert sum(tracker.counts()["line_crossings"].values()) == 1


def test_label_vote_is_stable_against_a_short_misclassification():
    frames = [[det(100 + 3 * i, 200, label="Nut" if i in (4, 5) else "Bolt")] for i in range(20)]
    tracker, hist = run(frames)
    assert {t["label"] for h in hist[8:] for t in h["tracks"]} == {"Bolt"} and tracker.counts()["by_class_at_confirmation"] == {"Bolt": 1}


def test_ids_are_never_reused_and_sessions_are_independent():
    a, _ = run([[det(100, 100)] * 1 for _ in range(6)] + [[] for _ in range(40)] + [[det(300, 300)] for _ in range(6)])
    assert sorted(a.ever_confirmed) == [1, 2]
    b, hist = run([[det(10, 10)] for _ in range(6)])
    assert sorted(b.ever_confirmed) == [1] and ids(hist[-1]) == [1]  # a fresh session starts again at 1: ids are per session


def test_iou_matrix_basics_and_empty_inputs():
    a = np.array([[0, 0, 10, 10]], float)
    assert iou_matrix(a, a)[0, 0] == 1.0 and iou_matrix(a, np.array([[20, 20, 30, 30]], float))[0, 0] == 0.0
    assert iou_matrix(np.zeros((0, 4)), a).shape == (0, 1)
    tracker = ByteTracker()
    assert tracker.update([], SHAPE) == {"tracks": [], "events": []}
