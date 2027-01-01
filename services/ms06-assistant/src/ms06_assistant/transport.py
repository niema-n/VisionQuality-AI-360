"""Read bounded JSON from operator-configured service origins."""

import json
import socket
from contextvars import ContextVar
from threading import Lock
from time import monotonic

import httpcore
import httpx


class Cancelled(Exception):
    """The caller withdrew the request that this upstream call served."""


class Link:
    """One upstream call: its client and the sockets it opened."""

    def __init__(self, client):
        self.client = client
        self.sockets = []

    def close(self):
        # Closing a socket does not wake a thread blocked in recv, shutdown does. Ollama sends nothing
        # until it has finished, so only a disconnect makes it stop generating.
        for sock in self.sockets:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        self.client.close()


class TrackedBackend(httpcore.SyncBackend):
    def __init__(self, link):
        super().__init__()
        self.link = link

    def connect_tcp(self, *args, **kwargs):
        stream = super().connect_tcp(*args, **kwargs)
        self.link.sockets.append(stream.get_extra_info("socket"))
        return stream


class Cancellation:
    """Disconnect every upstream call of one turn, which also stops Ollama generating."""

    def __init__(self):
        self._lock = Lock()
        self._clients = []
        self.cancelled = False

    def cancel(self):
        with self._lock:
            self.cancelled = True
            clients, self._clients = self._clients, []
        for client in clients:
            try:
                client.close()
            except Exception:  # noqa: BLE001 - closing a client that is mid-read can raise anything
                pass

    def bind(self, client):
        with self._lock:
            if self.cancelled:
                raise Cancelled
            self._clients.append(client)

    def release(self, client):
        with self._lock:
            if client in self._clients:
                self._clients.remove(client)


current = ContextVar("current_cancellation", default=None)


def fetch(origin, path, *, method="GET", headers=None, query=None, content=None, payload=None,
          seconds=5, maximum=256 * 1024):
    deadline = monotonic() + seconds
    token = current.get()
    transport = httpx.HTTPTransport()
    with httpx.Client(transport=transport, follow_redirects=False, timeout=httpx.Timeout(seconds, connect=3)) as client:
        link = Link(client)
        if token:
            transport._pool._network_backend = TrackedBackend(link)  # noqa: SLF001 - no public hook exists
            token.bind(link)
        try:
            with client.stream(method, origin + path, headers={"Accept-Encoding": "identity", **(headers or {})},
                               params=query, content=content, json=payload) as response:
                response.raise_for_status()
                if response.headers.get("content-encoding", "identity") != "identity":
                    raise ValueError("Unexpected upstream content encoding")
                raw = bytearray()
                for chunk in response.iter_raw():
                    if len(raw) + len(chunk) > maximum or monotonic() > deadline:
                        raise ValueError("Upstream response limit exceeded")
                    raw.extend(chunk)
        except Exception:
            if token and token.cancelled:
                raise Cancelled from None
            raise
        finally:
            if token:
                token.release(link)
    return json.loads(raw, parse_constant=reject_constant)


def reject_constant(value):
    raise ValueError(f"Invalid JSON constant {value}")
