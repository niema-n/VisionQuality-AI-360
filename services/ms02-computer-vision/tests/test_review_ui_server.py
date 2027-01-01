"""The fast human review page never shows the class, records what a person presses and writes checkable provenance."""

import csv
import importlib.util
import json
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

TOOLS = Path(__file__).parents[1] / "tools"
sys.path.insert(0, str(TOOLS))
spec = importlib.util.spec_from_file_location("review_ui_server", TOOLS / "review_ui_server.py")
ui = importlib.util.module_from_spec(spec)
sys.modules["review_ui_server"] = ui
spec.loader.exec_module(ui)
lr = ui.lr


@pytest.fixture
def sample(tmp_path):
    (tmp_path / "images").mkdir()
    rows = []
    for i in range(1, 61):
        name = f"SC-{i:03d}.jpg"
        (tmp_path / "images" / name).write_bytes(b"\xff\xd8jpeg")
        klass = "Bolt" if i <= 30 else "Screw"
        rows.append({"review_image": name, "original_class": klass, "xtl": 1, "ytl": 2, "xbr": 30, "ybr": 40,
                     "source_image": f"secret_{i}.jpg"})  # fmt: skip
    with (tmp_path / "review_manifest.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return tmp_path


def test_an_ai_or_empty_reviewer_name_is_refused(sample):
    for name in ("", "Claude", "AI", "assistant"):
        with pytest.raises(ValueError, match="person"):
            ui.Review(sample, name)


def test_the_page_data_never_contains_the_class_or_the_source_name(sample):
    review = ui.Review(sample, "Alice")
    payload = json.dumps({"items": review.items, "answers": review.answers()})
    assert "Bolt" not in payload and "Screw" not in payload and "secret_" not in payload and "original" not in payload
    assert set(review.items[0]) == {"file", "xtl", "ytl", "xbr", "ybr"}


def test_finishing_needs_every_image_and_the_file_passes_the_provenance_check(sample):
    review = ui.Review(sample, "Alice Martin")
    with pytest.raises(ValueError, match="not decided"):
        review.finish()
    with pytest.raises(ValueError):
        review.answer({"file": "SC-001.jpg", "decision": "undecided"})
    with pytest.raises(ValueError):
        review.answer({"file": "nope.jpg", "decision": "bolt"})
    for item in review.items:
        review.answer(
            {"file": item["file"], "decision": "bolt" if item["file"] <= "SC-030.jpg" else "screw", "cue": "none"}
        )
    written = Path(review.finish()["written"])
    human = json.loads(written.read_text(encoding="utf-8"))
    rows = lr.read_manifest(sample / "review_manifest.csv")
    assert human["kind"] == "human" and human["tool"] == "review_ui" and human["reviewer"] == "Alice Martin"
    assert lr.provenance_problems(human, lr.sha256(sample / "review_manifest.csv"), rows, lr.RULES["adopted"]) == []
    assert (sample / "review_ui_events.jsonl").read_text().count("\n") == 60
    resumed = ui.Review(sample, "Alice Martin")
    assert len(resumed.answers()) == 60 and resumed.started == review.started


def request(url, path, token="", data=None, method=None):
    req = urllib.request.Request(url + path, data=data, headers={"X-Token": token}, method=method)
    try:
        with urllib.request.urlopen(req) as reply:  # noqa: S310
            return reply.status, reply.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


def test_the_http_layer_needs_the_token_serves_only_listed_images_and_stays_local(sample):
    server, token = ui.serve(ui.Review(sample, "Alice"), port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}"
    try:
        assert request(url, "/")[0] == 403 and request(url, "/api/state")[0] == 403
        assert request(url, f"/?t={token}")[0] == 200
        status, body = request(url, "/api/state", token)
        assert status == 200 and b"Bolt" not in body and json.loads(body)["reviewer"] == "Alice"
        assert request(url, "/img/SC-001.jpg", token)[0] == 200
        assert (
            request(url, "/img/../review_manifest.csv", token)[0] == 404
            and request(url, "/img/secret.jpg", token)[0] == 404
        )
        assert (
            request(url, "/api/answer", token, data=json.dumps({"file": "SC-001.jpg", "decision": "screw"}).encode())[0]
            == 200
        )
        assert request(url, "/api/answer", token, data=b'{"file": "SC-001.jpg", "decision": "x"}')[0] == 422
        assert request(url, "/api/finish", token, data=b"{}")[0] == 422
    finally:
        server.shutdown()
        server.server_close()


def test_a_second_look_shows_only_the_listed_boxes_and_writes_an_adjudication_file(sample):
    review = ui.Review(sample, "Bob", only=["SC-003.jpg", "SC-040.jpg"])
    assert [i["file"] for i in review.items] == ["SC-003.jpg", "SC-040.jpg"]
    for item in review.items:
        review.answer({"file": item["file"], "decision": "screw", "cue": "none"})
    written = Path(review.finish()["written"])
    assert written.name == "adjudication.json" and (sample / "review_ui_events_adjudication.jsonl").is_file()
    document = json.loads(written.read_text(encoding="utf-8"))
    assert document["kind"] == "human" and [d["file"] for d in document["decisions"]] == ["SC-003.jpg", "SC-040.jpg"]
    assert not (sample / "human_decisions.json").exists()
