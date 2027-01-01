# ruff: noqa: E501
"""Cover the inspection workflow, isolation and concurrent human feedback."""

import hashlib
import io
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from vq360_jwt_contract import InvalidAccessToken, PrincipalType
from vq360_jwt_contract.authority import AuthorityError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from ms01_inspection.api import Settings, create_app  # noqa: E402
from ms01_inspection.images import inspect_image  # noqa: E402

OWNER = UUID("ccf1d16f-b7d5-47af-8ed9-19e3756643c4")
QUALITY = UUID("1a828e28-f803-43cd-b37c-b1cd194bd1a0")
OTHER = UUID("ca2b6f2d-01c3-4cf6-8be7-8dae8ad3cc8a")
ANALYTICS = UUID("4f0d34f2-6b2f-4b8c-9a50-2a7a39e0d111")


def png(value, *, compress=4):
    file = io.BytesIO()
    Image.new("RGB", (32, 24), (value, value, value)).save(file, format="PNG", compress_level=compress)
    return file.getvalue()


def headers(token, **extra):
    return {"Authorization": f"Bearer {token}", **extra}


class Tokens:
    def verify(self, value):
        rights = {
            "owner": (OWNER, {"inspections:read", "inspections:create"}),
            "reviewer": (QUALITY, {"inspections:read", "inspections:review", "inspections:export"}),
            "other": (OTHER, {"inspections:read"}),
            "revoked": (OWNER, {"inspections:read", "inspections:create"}),
            "analytics": (ANALYTICS, {"inspections:analytics"}),
        }
        if value not in rights:
            raise InvalidAccessToken()
        subject, permissions = rights[value]
        kind = PrincipalType.SERVICE if value == "analytics" else PrincipalType.USER
        return SimpleNamespace(kind=kind, subject=subject, permissions=permissions)


class Authority:
    broken = False

    def require(self, token, _permission):
        if self.broken:
            raise AuthorityError("session_authority_unavailable", 503)
        if token == "revoked":
            raise AuthorityError("inactive_session", 401)


def canonical_sha(body):
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def video_record(session="a" * 16, owner=str(OWNER), origin="simulation", tracks=2, **changes):
    items = [{"id": i, "label_at_confirmation": "Bolt", "label_final": "Bolt", "first_frame": 3, "last_frame": 40, "visible_frames": 30, "max_confidence": 0.9, "route_reason": "no_anomaly_model",
              "route_reasons": {"no_anomaly_model": 30}, "product": None, "outcome": "abstained", "analysis": {"status": "not_requested"}} for i in range(1, tracks + 1)]
    body = {"record_version": 1, "session_id": session, "owner": owner, "auth_session": None, "origin": origin, "source_declared": "simulation" if origin == "simulation" else "webcam", "declared_product": None,
            "started_at": "2026-12-27T20:00:00+00:00", "ended_at": "2026-12-27T20:01:00+00:00", "end_reason": "client_end", "frames_processed": 40, "frames_dropped": 1, "chain_head": "c" * 64, "chain_length": 40,
            "counts": {"unique_tracks_confirmed": tracks, "exits": 1, "visible": 1, "occluded": 0, "by_class_at_confirmation": {"Bolt": tracks}, "line_crossings": None}, "tracks": items,
            "events": [{"type": "enter", "id": 1, "label": "Bolt", "frame": 3, "seq": 1}, {"type": "exit", "id": 1, "label": "Bolt", "frame": 40, "reason": "left_frame", "seq": 2}], "events_truncated": 0,
            "abstentions": {"no_anomaly_model": tracks}, "analyses": {"enabled": False, "done": 0, "failed": 0, "unfinished": 0},
            "provenance": {"detector_sha256": "d" * 64, "detector_status": "exploratory_not_promoted", "tracker": "bytetrack-numpy/1", "tracker_params": {}, "policy_version": "l15c3-1", "reauth_refreshes": 1,
                           "reauth_max_s": 90.0, "images_kept": False}, "conformity_claimed": False, "scope": "experimental_not_qualified", **changes}
    return {**body, "record_sha256": canonical_sha(body)}


class Clients:
    broken = False
    records: dict = {}

    def video_sessions_of(self, owner):
        from ms01_inspection.domain import WorkflowError

        if self.broken:
            raise WorkflowError("upstream_unavailable", 503)
        return [{"session_id": r["session_id"], "ended_at": r["ended_at"], "origin": r["origin"], "end_reason": r["end_reason"], "frames_processed": r["frames_processed"],
                 "unique_tracks": r["counts"]["unique_tracks_confirmed"], "record_sha256": r["record_sha256"]} for r in self.records.values() if r["owner"] == owner]

    def video_session(self, session_id):
        from ms01_inspection.domain import WorkflowError

        if session_id not in self.records:
            raise WorkflowError("video_session_not_found", 404)
        return self.records[session_id]

    def inspect(self, product, _data, _info):
        from ms01_inspection.domain import WorkflowError

        if self.broken:
            raise WorkflowError("upstream_unavailable", 503)
        return {"l07_run_id": "a" * 32, "image_threshold": 2, "raw_score": 2.02, "model": "patchcore",
                "model_version": "b" * 64, "registry_version": 1, "above_threshold": True, "inference_ms": 12.5,
                "width": 32, "height": 24, "qualification": "experimental_candidate",
                "decision": "human_review_required" if product == "screw" else "experimental_anomaly"}


@pytest.fixture
def workflow(tmp_path):
    excluded = tmp_path / "blocked.txt"
    blocked = inspect_image(png(100))
    excluded.write_text(f"{blocked.sha256}\n{blocked.pixels_sha256}\n", encoding="ascii")
    authority, clients = Authority(), Clients()
    settings = Settings(database=tmp_path / "state.db", excluded_hashes=excluded)
    app = create_app(settings, tokens=Tokens(), authority=authority, clients=clients)
    with TestClient(app) as api:
        yield api, authority, clients


def submit(api, key="image-0001", value=20, token="owner", product="bottle", source="operational", data=None):
    return api.post("/v1/inspections", params={"product": product, "source": source},
                    content=png(value) if data is None else data,
                    headers=headers(token, **{"Content-Type": "image/png", "Idempotency-Key": key}))


def annotate(api, inspection_id, revision, token="reviewer", **changes):
    body = {"expected_revision": revision, "verdict": "normal", "reason": "Manual confirmation", **changes}
    return api.post(f"/v1/inspections/{inspection_id}/reviews", json=body, headers=headers(token))


def test_idempotency_history_ownership_and_screw_abstention(workflow):
    api, _, clients = workflow
    first = submit(api, product="screw")
    assert first.status_code == 201
    result = first.json()
    assert result["result"]["decision"] == "human_review_required"
    clients.broken = True
    replay = submit(api, product="screw")
    assert replay.status_code == 200 and replay.json()["id"] == result["id"]
    assert submit(api, value=21, product="screw").status_code == 409
    assert api.get(f"/v1/inspections/{result['id']}", headers=headers("other")).status_code == 404
    assert api.get("/v1/inspections", headers=headers("other")).json() == []
    assert api.get(f"/v1/inspections/{result['id']}/image", headers=headers("reviewer")).content == png(20)


def test_authority_and_upstream_fail_without_persisting(workflow):
    api, authority, clients = workflow
    assert submit(api, token="other").status_code == 403
    assert submit(api, token="wrong-audience").status_code == 401
    assert submit(api, token="revoked").status_code == 401
    authority.broken = True
    assert submit(api).json() == {"code": "session_authority_unavailable"}
    authority.broken = False
    clients.broken = True
    assert submit(api).status_code == 503
    assert api.get("/v1/inspections", headers=headers("owner")).json() == []


def test_known_test_images_remain_excluded_when_reencoded(workflow):
    api, _, _ = workflow
    assert submit(api, value=100).json() == {"code": "evaluation_image_excluded"}
    assert submit(api, data=png(100, compress=1)).json() == {"code": "evaluation_image_excluded"}
    assert submit(api, source="qualification").status_code == 403
    assert submit(api, data=b"not png").status_code == 422


def test_review_race_corrections_selection_and_export(workflow):
    api, _, _ = workflow
    parameters = {"product": "bottle"}
    path = "/v1/active-learning/candidates"
    created = [submit(api, f"image-00{value}", value).json() for value in (20, 21, 220, 20)]
    queue = api.get(path, params=parameters, headers=headers("reviewer")).json()
    assert len(queue) == 2
    inspection_id = created[0]["id"]
    assert annotate(api, inspection_id, 0, token="owner").status_code == 403
    with ThreadPoolExecutor(2) as pool:
        results = sorted(pool.map(lambda _: annotate(api, inspection_id, 0).status_code, range(2)))
    assert results == [201, 409]
    corrected = annotate(api, inspection_id, 1, verdict="defect", defect_type="scratch",
                         regions=[{"label": "scratch", "box": [0.1, 0.2, 0.4, 0.6]}])
    assert corrected.status_code == 201
    item = api.get(f"/v1/inspections/{inspection_id}", headers=headers("owner")).json()
    assert item["result"] == created[0]["result"] and item["revision"] == 2
    assert [review["payload"]["verdict"] for review in item["reviews"]] == ["normal", "defect"]
    assert len(api.get(path, params=parameters, headers=headers("reviewer")).json()) == 1
    export = api.get("/v1/annotation-exports", params=parameters, headers=headers("reviewer")).json()
    assert len(export["annotations"]) == 1 and export["annotations"][0]["revision"] == 2


def test_analytics_is_machine_only_anonymous_and_follows_human_updates(workflow):
    api, _, _ = workflow
    path = "/v1/analytics/records"
    created = [submit(api, f"image-00{value}", value).json() for value in (20, 80)]
    assert api.get(path, headers=headers("reviewer")).status_code == 403
    assert api.get(path, headers=headers("owner")).status_code == 403
    assert api.get(path).status_code == 401
    page = api.get(path, headers=headers("analytics")).json()
    assert [item["id"] for item in page["records"]] == [item["id"] for item in created]
    first = page["records"][0]
    assert "owner" not in first and first["brightness"] == 20 and first["contrast"] == 0 and first["red"] == 20
    assert first["verdict"] is None and first["model_version"] == "b" * 64
    assert api.get(path, params={"after_time": "", "after_id": ""}, headers=headers("analytics")).status_code == 200
    cursor = {"after_time": page["next_after_time"], "after_id": page["next_after_id"]}
    assert api.get(path, params=cursor, headers=headers("analytics")).json()["records"] == []
    assert annotate(api, created[0]["id"], 0, verdict="defect", defect_type="scratch").status_code == 201
    changed = api.get(path, params=cursor, headers=headers("analytics")).json()["records"]
    assert [(item["id"], item["verdict"], item["defect_type"]) for item in changed] == [
        (created[0]["id"], "defect", "scratch")]
    assert api.get(path, params={"limit": 1, "product": "screw"}, headers=headers("analytics")).json()["records"] == []


# --------------------------------------------------------------------------- L15C.4B: persisted video sessions
def persist_video(api, session="a" * 16, token="owner"):
    return api.post("/v1/video-sessions", json={"session_id": session}, headers=headers(token))


@pytest.fixture
def video(workflow):
    api, authority, clients = workflow
    clients.records = {}
    return api, authority, clients


def test_video_session_is_persisted_once_bound_to_its_owner_with_provenance(video):
    api, authority, clients = video
    clients.records["a" * 16] = video_record()
    first = persist_video(api)
    assert first.status_code == 201
    item = first.json()
    assert item["owner"] == str(OWNER) and item["origin"] == "simulation" and item["fetched_from"] == "ms02-vision" and item["conformity_claimed"] is False
    assert item["provenance"]["images_kept"] is False and item["chain_head"] == "c" * 64 and item["unique_tracks"] == 2 and len(item["tracks"]) == 2 and len(item["events"]) == 2
    replay = persist_video(api)
    assert replay.status_code == 200 and replay.json()["persisted_at"] == item["persisted_at"] and replay.json()["record_sha256"] == item["record_sha256"]
    clients.records.clear()  # MS02 restarted and forgot the record: replaying is still answered from MS01's own storage
    assert persist_video(api).status_code == 200 and persist_video(api, "9" * 16).status_code == 404
    clients.records["a" * 16] = video_record()
    clients.records["a" * 16] = video_record(frames_dropped=7)  # the same id with a DIFFERENT record can never replace the stored one
    again = persist_video(api)
    assert again.status_code == 200 and again.json()["record_sha256"] == item["record_sha256"] and again.json()["frames_dropped"] == item["frames_dropped"]
    assert persist_video(api, token="other").status_code == 403  # read-only: no inspections:create
    assert persist_video(api, token="revoked").status_code == 401
    authority.broken = True
    assert persist_video(api).json() == {"code": "session_authority_unavailable"}  # fail closed
    authority.broken = False


def test_a_forged_foreign_or_unknown_record_is_refused_and_nothing_is_stored(video):
    api, _, clients = video
    clients.records["b" * 16] = video_record("b" * 16, owner=str(OTHER))  # another user's session looks like an unknown one
    assert persist_video(api, "b" * 16).status_code == 404
    assert persist_video(api, "c" * 16).status_code == 404  # unknown to MS02
    for session, changes in (("d" * 16, {"conformity_claimed": True}), ("e" * 16, {"scope": "qualified"}), ("f" * 16, {"origin": "physical_verified"})):
        record = video_record(session, **changes)
        clients.records[session] = record
        assert persist_video(api, session).status_code == 503
    forged = video_record("1" * 16)
    forged["frames_processed"] = 999  # the hash no longer matches the content
    clients.records["1" * 16] = forged
    assert persist_video(api, "1" * 16).json() == {"code": "invalid_video_session_provenance"}
    images = video_record("2" * 16)
    images["provenance"]["images_kept"] = True
    images["record_sha256"] = canonical_sha({k: v for k, v in images.items() if k != "record_sha256"})
    clients.records["2" * 16] = images
    assert persist_video(api, "2" * 16).status_code == 503
    assert api.get("/v1/video-sessions", headers=headers("reviewer")).json() == []
    assert api.post("/v1/video-sessions", json={"session_id": "not-an-id"}, headers=headers("owner")).status_code == 422


def test_video_history_is_isolated_and_reviewers_see_everything(video):
    api, _, clients = video
    clients.records["a" * 16] = video_record()
    assert persist_video(api).status_code == 201
    mine = api.get("/v1/video-sessions", headers=headers("owner")).json()
    assert [m["session_id"] for m in mine] == ["a" * 16] and "tracks" not in mine[0]
    assert api.get("/v1/video-sessions", headers=headers("other")).json() == []
    assert api.get(f"/v1/video-sessions/{'a' * 16}", headers=headers("other")).status_code == 404
    assert api.get(f"/v1/video-sessions/{'a' * 16}", headers=headers("owner")).json()["tracks"][0]["route_reason"] == "no_anomaly_model"
    assert api.get(f"/v1/video-sessions/{'a' * 16}", headers=headers("reviewer")).status_code == 200
    assert len(api.get("/v1/video-sessions", headers=headers("reviewer")).json()) == 1
    assert api.get("/v1/video-sessions", params={"origin": "physical_unverified"}, headers=headers("owner")).json() == []
    assert api.get("/v1/video-sessions", headers={"Authorization": "Bearer wrong-audience"}).status_code == 401


def test_video_sessions_survive_a_restart_and_concurrent_persistence_stores_one(tmp_path):
    excluded = tmp_path / "blocked.txt"
    excluded.write_text(f"{'0' * 64}\n", encoding="ascii")
    clients = Clients()
    clients.records = {"a" * 16: video_record()}
    settings = Settings(database=tmp_path / "state.db", excluded_hashes=excluded)
    with TestClient(create_app(settings, tokens=Tokens(), authority=Authority(), clients=clients)) as api, ThreadPoolExecutor(8) as pool:
        codes = sorted(r.status_code for r in pool.map(lambda _: persist_video(api), range(8)))
    assert codes == [200] * 7 + [201]
    with TestClient(create_app(settings, tokens=Tokens(), authority=Authority(), clients=clients)) as again:  # a brand-new process on the same database
        restored = again.get(f"/v1/video-sessions/{'a' * 16}", headers=headers("owner")).json()
    assert restored["unique_tracks"] == 2 and restored["record_sha256"] == clients.records["a" * 16]["record_sha256"]


def test_video_event_feed_for_ms05_separates_simulation_from_physical_and_is_machine_only(video):
    api, _, clients = video
    clients.records["a" * 16] = video_record("a" * 16, origin="simulation")
    clients.records["b" * 16] = video_record("b" * 16, origin="physical_unverified", tracks=1)
    assert persist_video(api, "a" * 16).status_code == 201 and persist_video(api, "b" * 16).status_code == 201
    assert api.get("/v1/analytics/video-events", headers=headers("owner")).status_code == 403  # a human token never reads the feed
    page = api.get("/v1/analytics/video-events", headers=headers("analytics")).json()
    assert len(page["events"]) == (2 + 2) + (2 + 1)  # enter/exit events plus one abstention per track, for both sessions
    kinds = {(e["origin"], e["type"]) for e in page["events"]}
    assert ("simulation", "enter") in kinds and ("simulation", "abstention") in kinds and ("physical_unverified", "abstention") in kinds
    assert all("owner" not in e for e in page["events"])
    physical = api.get("/v1/analytics/video-events", params={"origin": "physical_unverified"}, headers=headers("analytics")).json()["events"]
    assert physical and {e["origin"] for e in physical} == {"physical_unverified"}
    seen, after = [], {}
    while True:  # paging is stable and complete
        part = api.get("/v1/analytics/video-events", params={"limit": 2, **after}, headers=headers("analytics")).json()
        if not part["events"]:
            break
        seen += [(e["session_id"], e["seq"]) for e in part["events"]]
        after = {"after_time": part["next_after_time"], "after_id": part["next_after_id"], "after_seq": part["next_after_seq"]}
    assert len(seen) == len(set(seen)) == len(page["events"])


def test_recovery_lists_only_the_callers_unpersisted_sessions_and_persists_them_through_the_verified_path(video):
    api, authority, clients = video
    clients.records = {"a" * 16: video_record("a" * 16), "b" * 16: video_record("b" * 16, origin="physical_unverified"), "c" * 16: video_record("c" * 16, owner=str(OTHER)), "d" * 16: video_record("d" * 16)}
    forged = video_record("e" * 16)
    forged["frames_processed"] = 999  # does not hash to itself
    clients.records["e" * 16] = forged
    assert persist_video(api, "a" * 16).status_code == 201  # already stored: not offered again
    listing = api.get("/v1/video-sessions/recoverable", headers=headers("owner"))
    assert listing.status_code == 200 and sorted(r["session_id"] for r in listing.json()) == ["b" * 16, "d" * 16, "e" * 16]  # never the other user's, never the stored one
    assert api.get("/v1/video-sessions/recoverable", headers=headers("other")).status_code == 403 and api.get("/v1/video-sessions/recoverable").status_code == 401
    assert api.post("/v1/video-sessions/recover", headers=headers("revoked")).status_code == 401
    report = api.post("/v1/video-sessions/recover", headers=headers("owner")).json()
    assert sorted(report["recovered"]) == ["b" * 16, "d" * 16] and report["failed"] == [{"session_id": "e" * 16, "code": "invalid_video_session_provenance"}]  # the forged one is refused
    assert api.post("/v1/video-sessions/recover", headers=headers("owner")).json()["recovered"] == []  # nothing recovered twice
    stored = {m["session_id"]: m["origin"] for m in api.get("/v1/video-sessions", headers=headers("owner")).json()}
    assert stored == {"a" * 16: "simulation", "b" * 16: "physical_unverified", "d" * 16: "simulation"} and api.get("/v1/video-sessions", headers=headers("other")).json() == []
    clients.broken = True
    assert api.get("/v1/video-sessions/recoverable", headers=headers("owner")).status_code == 503  # MS02 down: fail closed, nothing guessed
    authority.broken = True
    assert api.post("/v1/video-sessions/recover", headers=headers("owner")).json() == {"code": "session_authority_unavailable"}
