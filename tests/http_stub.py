from __future__ import annotations

import json
import threading
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class StubHttpServer:
    """Tiny local HTTP server returning queued JSON/raw responses for client tests."""

    def __init__(self, responses: dict[tuple[str, str], list[tuple[int, object]]]) -> None:
        self._responses: dict[tuple[str, str], deque[tuple[int, object]]] = {
            key: deque(values) for key, values in responses.items()
        }
        self.requests: list[tuple[str, str]] = []
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def _respond(self) -> None:
                key = (self.command, self.path)
                stub.requests.append(key)
                queue = stub._responses.get(key)
                if not queue:
                    status = 404
                    payload: object = {
                        "error": {"code": "not_found", "message": "stub route not found"}
                    }
                elif len(queue) > 1:
                    status, payload = queue.popleft()
                else:
                    status, payload = queue[0]

                body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:
                self._respond()

            def do_POST(self) -> None:
                self._respond()

            def log_message(self, format: str, *args: object) -> None:
                del format, args

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(
            target=self._server.serve_forever,
            kwargs={"poll_interval": 0.01},
            daemon=True,
        )
        self._thread.start()

    @property
    def port(self) -> int:
        return self._server.server_port

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=2.0)
