# ruff: noqa: E501
"""MS05 video-event ingestion: pagination, idempotence, resumption after a failure, strict simulation / physical separation."""
from types import SimpleNamespace
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from vq360_jwt_contract import InvalidAccessToken, PrincipalType

from ms05_quality import cycle
from ms05_quality.api import create_app
from ms05_quality.settings import Settings
from ms05_quality.source import SourceError
from ms05_quality.store import Conflict, Store

MANAGER = UUID("1a828e28-f803-43cd-b37c-b1cd194bd1a0")


def event(origin, session, seq, kind="enter", at=None):
    return {"session_id": session, "seq": seq, "type": kind, "track_id": 1, "label": "Bolt", "frame": seq, "detail": {"reason": "x"}, "origin": origin, "persisted_at": f"2026-12-27T20:00:{seq if at is None else at:02d}+00:00"}


class Feed:
    """A scripted MS01: per origin a list of pages; `fail_after` raises once after that many pages of an origin."""

    def __init__(self, pages):
        self.pages, self.fail_after, self.calls = pages, {}, []

    def video_pages(self, origin, after_time, after_id, after_seq):
        self.calls.append((origin, after_time, after_id, after_seq))
        skip = 0
        for index, page in enumerate(self.pages.get(origin, [])):
            if (page[-1]["persisted_at"], page[-1]["session_id"], page[-1]["seq"]) <= (after_time, after_id, after_seq):
                skip = index + 1
        for index, page in enumerate(self.pages.get(origin, [])[skip:]):
            if self.fail_after.get(origin) == index:
                self.fail_after.pop(origin)
                raise SourceError("source_unavailable")
            last = page[-1]
            yield page, (last["persisted_at"], last["session_id"], last["seq"])


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "quality.db")


SETTINGS = Settings()
SIM = [[event("simulation", "a" * 16, 1), event("simulation", "a" * 16, 2, "abstention")], [event("simulation", "a" * 16, 3, "exit"), event("simulation", "b" * 16, 1, at=4)]]
PHY = [[event("physical_unverified", "c" * 16, 1), event("physical_unverified", "c" * 16, 2, "abstention")]]


def test_pages_are_ingested_per_origin_without_ever_mixing(store):
    result = cycle.sync_video(SETTINGS, store, Feed({"simulation": SIM, "physical_unverified": PHY}))
    assert result == {"fetched": {"simulation": 4, "physical_unverified": 2}, "failed": {}}
    summary = store.video_summary()
    assert summary["simulation"]["events"] == 4 and summary["simulation"]["sessions"] == 2 and summary["simulation"]["by_type"] == {"enter": 2, "abstention": 1, "exit": 1}
    assert summary["physical_unverified"]["events"] == 2 and summary["physical_unverified"]["sessions"] == 1
    with store.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM video_events WHERE origin='simulation' AND session_id='c'||?", ("c" * 15,)).fetchone()[0] == 0  # a physical session never sits in the simulation stream


def test_a_second_run_resumes_from_the_cursor_and_replays_are_idempotent(store):
    feed = Feed({"simulation": SIM, "physical_unverified": PHY})
    cycle.sync_video(SETTINGS, store, feed)
    again = cycle.sync_video(SETTINGS, store, feed)
    assert again["fetched"] == {"simulation": 0, "physical_unverified": 0} and store.video_summary()["simulation"]["events"] == 4
    assert feed.calls[-2][1:] == (SIM[-1][-1]["persisted_at"], "b" * 16, 1)  # the second run starts AFTER the last stored event
    assert store.upsert_video_events("simulation", SIM[0], ("", "", 0)) == 0  # replaying an old page inserts nothing
    assert store.video_summary()["simulation"]["events"] == 4


def test_a_failure_in_the_middle_keeps_the_cursor_and_the_next_run_completes_without_loss_or_duplicate(store):
    feed = Feed({"simulation": SIM, "physical_unverified": PHY})
    feed.fail_after["simulation"] = 1  # the second page of the simulation stream fails
    first = cycle.sync_video(SETTINGS, store, feed)
    assert first["failed"] == {"simulation": "source_unavailable"} and first["fetched"] == {"simulation": 2, "physical_unverified": 2}  # the other origin is untouched
    assert store.video_summary()["simulation"]["events"] == 2 and store.video_summary()["simulation"]["last_error"] == "source_unavailable"
    second = cycle.sync_video(SETTINGS, store, feed)
    assert second["fetched"]["simulation"] == 2 and second["failed"] == {}
    assert store.video_summary()["simulation"]["events"] == 4 and store.video_summary()["simulation"]["last_error"] is None


def test_an_event_of_another_origin_is_refused_and_nothing_is_stored(store):
    poisoned = {"simulation": [[event("simulation", "a" * 16, 1), event("physical_unverified", "c" * 16, 1)]]}

    class Strict(Feed):
        def video_pages(self, origin, *cursor):  # what Ms01Source does: refuse the whole page
            for page, position in super().video_pages(origin, *cursor):
                if any(e["origin"] != origin for e in page):
                    raise SourceError("video_origin_mismatch")
                yield page, position

    result = cycle.sync_video(SETTINGS, store, Strict(poisoned))
    assert result["failed"] == {"simulation": "video_origin_mismatch"} and store.video_summary()["simulation"]["events"] == 0
    with pytest.raises(Conflict):
        store.upsert_video_events("simulation", [event("physical_unverified", "c" * 16, 1)], ("t", "i", 1))  # the store refuses it too
    assert store.video_summary()["physical_unverified"]["events"] == 0


class Tokens:
    def verify(self, value):
        if value not in {"reader", "machine"}:
            raise InvalidAccessToken()
        return SimpleNamespace(kind=PrincipalType.SERVICE if value == "machine" else PrincipalType.USER, subject=MANAGER, permissions={"quality:read"})


def test_summary_endpoint_exposes_the_two_origins_separately_and_requires_a_human_reader(store):
    cycle.sync_video(SETTINGS, store, Feed({"simulation": SIM, "physical_unverified": PHY}))
    with TestClient(create_app(SETTINGS, tokens=Tokens(), store=store, authority=SimpleNamespace(require=lambda *a: None))) as api:
        assert api.get("/v1/video-events/summary").status_code == 401
        assert api.get("/v1/video-events/summary", headers={"Authorization": "Bearer machine"}).status_code == 403
        body = api.get("/v1/video-events/summary", headers={"Authorization": "Bearer reader"}).json()
    assert body["simulation"]["events"] == 4 and body["physical_unverified"]["events"] == 2 and "total" not in body and "conformity" in body["note"]
    assert body["simulation"]["cursor"]["after_seq"] == 1 and body["physical_unverified"]["by_type"] == {"enter": 1, "abstention": 1}
