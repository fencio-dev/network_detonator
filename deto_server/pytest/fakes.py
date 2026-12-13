"""Test doubles for the server tests."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from connectors.models import ConnectorAnswer


class FakeConnector:
    """A connector that returns a fixed answer and remembers what it saw."""

    def __init__(self, answer: ConnectorAnswer, scope: str = "all") -> None:
        self.answer = answer
        self.seen: list = []

        class Config:
            name = answer.source
            role = answer.role
        Config.scope = scope
        self.config = Config

    def judge(self, evidence):
        self.seen.append(evidence)
        return self.answer


class FakeDecisionService:
    """A decision service over HTTP that gives a fixed answer."""

    def __init__(self, answer):
        self.seen = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                size = int(self.headers.get("Content-Length", 0))
                outer.seen.append(json.loads(self.rfile.read(size)))
                out = json.dumps(answer).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(out)

            def log_message(self, *args):
                pass

        self._server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self._server.serve_forever,
                         daemon=True).start()
        self.url = f"http://127.0.0.1:{self._server.server_port}/evidence"

    def close(self):
        self._server.shutdown()


def read_traces(data_dir: Path):
    """Every trace line under a data folder, oldest first."""
    lines = [json.loads(text)
             for path in sorted(data_dir.glob("traces/*/*.jsonl"))
             for text in path.read_text().splitlines()]
    return sorted(lines, key=lambda line: line["ts"])
