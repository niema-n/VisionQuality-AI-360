"""A fast local page for the human blind review of a spot-check sample (keys B S N W U X), with provenance.

  review_ui_server.py --out SAMPLE_DIR --reviewer "Your Name" [--port 8766]
Open the printed address (127.0.0.1 only, one-time token). The page shows each box cropped, never the original class and
never the AI proposal: the server only sends the neutral image names and the box. Every answer is appended to
<out>/review_ui_events.jsonl with its time; `Terminer` writes <out>/human_decisions.json in the format that
light_review.py checks: kind human, the reviewer name typed on the command line, tool review_ui, rule version, manifest
SHA-256, start and end time. The name must be a person's: ai, claude, assistant and similar are refused. This tool records
what a person presses; it cannot and does not decide anything itself.
"""

# ruff: noqa: E501
from __future__ import annotations

import argparse
import csv
import json
import secrets
import sys
import urllib.parse
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import light_review as lr  # noqa: E402

HERE = Path(__file__).resolve().parent


class Review:
    def __init__(self, out: Path, reviewer: str, only: list[str] | None = None):
        name = reviewer.strip()
        if not name or name.lower() in lr.LIGHT["ai_names_refused_as_human"]:
            raise ValueError("the reviewer must be the name of a person, not an AI or empty")
        self.out, self.reviewer, self.adjudication = out, name, only is not None
        with (out / "review_manifest.csv").open(encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.DictReader(handle))
        # only what a reviewer may see: neutral name and box geometry, never the class
        self.items = sorted(({"file": r["review_image"], **{k: float(r[k]) for k in ("xtl", "ytl", "xbr", "ybr")}} for r in rows),
                            key=lambda r: r["file"])  # fmt: skip
        if only is not None:  # second look: only the listed boxes, written as an adjudication file
            self.items = [i for i in self.items if i["file"] in set(only)]
        self.events_path = out / (
            "review_ui_events_adjudication.jsonl" if only is not None else "review_ui_events.jsonl"
        )
        self.events = (
            [json.loads(line) for line in self.events_path.read_text(encoding="utf-8").splitlines()]
            if self.events_path.is_file()
            else []
        )
        self.started = self.events[0]["utc"] if self.events else datetime.now(UTC).isoformat()

    def answers(self) -> dict:
        return {e["file"]: {k: e[k] for k in ("decision", "cue", "note")} for e in self.events}

    def answer(self, body: dict) -> None:
        if body.get("file") not in {i["file"] for i in self.items} or body.get("decision") not in lr.DECISIONS - {
            "undecided"
        }:
            raise ValueError("unknown image or decision")
        event = {"file": body["file"], "decision": body["decision"], "cue": str(body.get("cue", "none")),
                 "note": str(body.get("note", ""))[:500], "utc": datetime.now(UTC).isoformat()}  # fmt: skip
        self.events.append(event)
        with self.events_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(event) + "\n")
        if len(self.events) == 1:
            self.started = event["utc"]

    def finish(self) -> dict:
        answers = self.answers()
        missing = [i["file"] for i in self.items if i["file"] not in answers]
        if missing:
            raise ValueError(f"{len(missing)} images are not decided yet")
        document = {"kind": "human", "reviewer": self.reviewer, "tool": "review_ui", "rules_version": lr.RULES["adopted"],
                    "manifest_sha256": lr.sha256(self.out / "review_manifest.csv"), "started_utc": self.started,
                    "ended_utc": datetime.now(UTC).isoformat(),
                    "decisions": [{"file": f, **answers[f]} for f in sorted(answers)]}  # fmt: skip
        target = self.out / ("adjudication.json" if self.adjudication else "human_decisions.json")
        target.write_text(json.dumps(document, indent=1), encoding="utf-8")
        return {"written": str(target)}


def make_handler(review: Review, token: str, port: int):
    page = (HERE / "review_ui" / "index.html").read_bytes()
    origins = {f"http://127.0.0.1:{port}", f"http://localhost:{port}"}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, status: int, body: bytes, kind: str = "application/json"):
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def ok(self, url) -> bool:
            origin = self.headers.get("Origin")
            query = urllib.parse.parse_qs(url.query).get("t")
            return (self.headers.get("X-Token") == token or query == [token]) and (origin is None or origin in origins)

        def do_GET(self):
            url = urllib.parse.urlparse(self.path)
            if not self.ok(url):
                return self.reply(403, b'{"reason": "forbidden"}')
            if url.path == "/":
                return self.reply(200, page, "text/html; charset=utf-8")
            if url.path == "/api/state":
                state = {"items": review.items, "answers": review.answers(), "reviewer": review.reviewer,
                         "rules_version": lr.RULES["adopted"]}  # fmt: skip
                return self.reply(200, json.dumps(state).encode())
            if url.path.startswith("/img/"):
                name = Path(urllib.parse.unquote(url.path[5:])).name
                path = review.out / "images" / name
                if name in {i["file"] for i in review.items} and path.is_file():
                    return self.reply(200, path.read_bytes(), "image/jpeg" if name.endswith(".jpg") else "image/png")
            self.reply(404, b'{"reason": "not found"}')

        def do_POST(self):
            url = urllib.parse.urlparse(self.path)
            if not self.ok(url):
                return self.reply(403, b'{"reason": "forbidden"}')
            try:
                length = int(self.headers.get("Content-Length") or 0)
                if url.path == "/api/answer":
                    review.answer(json.loads(self.rfile.read(length)))
                    return self.reply(200, b"{}")
                if url.path == "/api/finish":
                    return self.reply(200, json.dumps(review.finish()).encode())
            except (ValueError, KeyError, TypeError) as error:
                return self.reply(422, json.dumps({"reason": str(error)}).encode())
            self.reply(404, b'{"reason": "not found"}')

    return Handler


def serve(review: Review, port: int = 8766, token: str | None = None):
    token = token or secrets.token_urlsafe(16)
    server = ThreadingHTTPServer(("127.0.0.1", port), BaseHTTPRequestHandler)
    server.RequestHandlerClass = make_handler(review, token, server.server_port)
    return server, token


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--reviewer", required=True)
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--only-file", type=Path, help="second look: a text file with the image names to adjudicate")
    args = parser.parse_args()
    only = args.only_file.read_text(encoding="utf-8").split() if args.only_file else None
    try:
        server, token = serve(Review(args.out, args.reviewer, only), args.port)
    except (OSError, ValueError, KeyError) as error:
        print(f"refused: {error}", file=sys.stderr)
        return 2
    print(f"Review page: http://127.0.0.1:{args.port}/?t={token}   (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
