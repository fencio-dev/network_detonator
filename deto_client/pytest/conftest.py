"""Shared fixtures for the client's tests."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from connection.client import DetonatorClient
from connection.config import Config


class FakeServer:
    """A fake detonator server that records what it is sent."""

    def __init__(self, reply):
        self.seen = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                size = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(size) or b"{}")
                outer.seen.append({"route": self.path, "body": body,
                                   "auth": self.headers.get("Authorization")})
                try:
                    out = json.dumps(reply(self.path, body)).encode()
                except Exception:
                    self.send_response(500)
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(out)

            def log_message(self, *args):
                pass

        self._server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self._server.serve_forever,
                         daemon=True).start()
        self.url = f"http://127.0.0.1:{self._server.server_port}"

    def close(self):
        self._server.shutdown()


@pytest.fixture
def fake_server():
    """Start fake servers; all are stopped after the test."""
    started = []

    def start(reply):
        server = FakeServer(reply)
        started.append(server)
        return server
    yield start
    for server in started:
        server.close()


@pytest.fixture
def client_for(tmp_path):
    """Build a client for a server address, with sudo already cached."""
    def build(url, token=""):
        (tmp_path / "sudo.json").write_text(
            json.dumps({"root": False, "at": 4_000_000_000}))
        return DetonatorClient(Config(home=tmp_path, url=url, token=token,
                                      timeout_s=3))
    return build
