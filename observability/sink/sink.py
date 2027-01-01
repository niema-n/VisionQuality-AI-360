"""Local Alertmanager webhook sink: logs every notification (JSON line) and keeps the last 200 for qualification."""
# ruff: noqa: E501
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

LOCK = threading.Lock()
RECEIVED: list[dict] = []


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):  # noqa: N802
        body = self.rfile.read(min(int(self.headers.get("Content-Length", 0)), 1_000_000))
        try:
            payload = json.loads(body)
        except ValueError:
            self.send_response(400)
            self.end_headers()
            return
        entry = {
            "receiver": self.path.strip("/"),
            "status": payload.get("status"),
            "alerts": [
                {"alertname": a["labels"].get("alertname"), "service": a["labels"].get("service"), "status": a.get("status")}
                for a in payload.get("alerts", [])
            ],
        }
        with LOCK:
            RECEIVED.append(entry)
            del RECEIVED[:-200]
        print(json.dumps(entry), flush=True)
        self.send_response(200)
        self.end_headers()

    def do_GET(self):  # noqa: N802
        with LOCK:
            data = json.dumps(RECEIVED).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *_):  # silence the default access log
        pass


HTTPServer(("0.0.0.0", 9099), Handler).serve_forever()
