import importlib.util
import json
import pathlib
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

SCRIPT = pathlib.Path(__file__).resolve().parents[2] / "scripts" / "coder-ollama-provider.py"


@pytest.fixture(scope="session")
def mod():
    spec = importlib.util.spec_from_file_location("coder_ollama_provider", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules["coder_ollama_provider"] = module
    spec.loader.exec_module(module)
    return module


class StubCoder:
    """In-memory /api/v2/ai/providers. `writes` records (method, path, body)."""

    def __init__(self):
        self.providers = []
        self.writes = []
        self.fail_status = None
        self._server = None

    @property
    def url(self):
        return f"http://127.0.0.1:{self._server.server_address[1]}"


@pytest.fixture
def stub():
    state = StubCoder()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, status, body):
            raw = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _body(self):
            length = int(self.headers.get("Content-Length") or 0)
            return json.loads(self.rfile.read(length)) if length else None

        def do_GET(self):
            if state.fail_status:
                return self._send(state.fail_status, {"message": "nope"})
            self._send(200, state.providers)

        def do_POST(self):
            body = self._body()
            state.writes.append(("POST", self.path, body))
            created = {k: v for k, v in body.items() if k != "api_keys"}
            created["id"] = f"p{len(state.providers) + 1}"
            state.providers.append(created)
            self._send(201, created)

        def do_PATCH(self):
            body = self._body()
            state.writes.append(("PATCH", self.path, body))
            pid = self.path.rsplit("/", 1)[-1]
            for p in state.providers:
                if p["id"] == pid:
                    p.update(body)
            self._send(200, {})

    state._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=state._server.serve_forever, daemon=True).start()
    yield state
    state._server.shutdown()
    state._server.server_close()
