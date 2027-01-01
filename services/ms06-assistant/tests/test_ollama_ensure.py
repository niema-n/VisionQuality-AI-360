"""Exercise the Ollama start-up helper against a local fake server."""

import argparse
import importlib.util
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location(
    "ollama_ensure", Path(__file__).parents[1] / "deploy" / "ollama_ensure.py"
)
ensure = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ensure)


def serve(digest=ensure.DIGEST, models=True):
    state = {"loaded": False, "generated": []}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, body):
            raw = json.dumps(body).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            if self.path == "/api/version":
                self.reply({"version": "0.0-test"})
            elif self.path == "/api/tags":
                self.reply({"models": [{"name": ensure.MODEL, "digest": digest}] if models else []})
            else:
                self.reply({"models": [{"name": ensure.MODEL, "digest": digest, "size": 7}] if state["loaded"] else []})

        def do_POST(self):
            state["generated"].append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            state["loaded"] = True
            self.reply({"done": True})

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, state, f"http://127.0.0.1:{server.server_port}"


def namespace(url, **overrides):
    values = dict(
        url=url,
        model=ensure.MODEL,
        digest=ensure.DIGEST,
        keep_alive="30m",
        start_timeout=1,
        no_preload=False,
        log="unused.log",
    )
    return argparse.Namespace(**{**values, **overrides})


def test_running_server_is_verified_and_preloaded_with_keep_alive():
    server, state, url = serve()
    try:
        result = ensure.ensure(namespace(url))
    finally:
        server.shutdown()
    assert result["started"] is False and result["digest_verified"] and result["resident"]
    assert state["generated"] == [{"model": ensure.MODEL, "prompt": "", "keep_alive": "30m"}]


def test_digest_mismatch_and_missing_model_fail_without_pulling():
    for kwargs, message in (({"digest": "0" * 64}, "has digest"), ({"models": False}, "not installed")):
        server, state, url = serve(**kwargs)
        try:
            with pytest.raises(RuntimeError, match=message):
                ensure.ensure(namespace(url))
        finally:
            server.shutdown()
        assert state["generated"] == []


def test_unreachable_server_without_executable_reports_and_downloads_nothing(monkeypatch):
    monkeypatch.setattr(ensure, "executable", lambda: None)
    with pytest.raises(RuntimeError, match="not installed"):
        ensure.ensure(namespace("http://127.0.0.1:9"))


def test_server_that_never_answers_times_out_after_start(monkeypatch, tmp_path):
    started = []
    monkeypatch.setattr(ensure, "executable", lambda: "fake")
    monkeypatch.setattr(ensure, "start", lambda *args: started.append(args))
    with pytest.raises(RuntimeError, match="did not answer"):
        ensure.ensure(namespace("http://127.0.0.1:9", start_timeout=0.6, log=str(tmp_path / "x.log")))
    assert len(started) == 1
