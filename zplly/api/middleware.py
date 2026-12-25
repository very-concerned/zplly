"""ASGI middleware for bounding HTTP request bodies."""

from __future__ import annotations

from starlette.datastructures import Headers
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from zplly.api.errors import error_response


class RequestSizeLimitMiddleware:
    """Reject request bodies larger than ``max_bytes``, including chunked bodies.

    The body is buffered up to the limit and replayed to the application. This
    keeps the size check outside FastAPI's body parsing, which would otherwise
    turn an oversized streaming body into a generic 400 parsing error.
    """

    def __init__(self, app: ASGIApp, *, max_bytes: int) -> None:
        if max_bytes < 1:
            raise ValueError("max_bytes must be at least 1")
        self._app = app
        self._max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return

        content_length = Headers(scope=scope).get("content-length")
        if content_length is not None:
            try:
                declared_length = int(content_length)
            except ValueError:
                declared_length = 0
            if declared_length > self._max_bytes:
                await self._send_too_large(scope, receive, send)
                return

        body = bytearray()
        while True:
            message = await receive()
            message_type = message.get("type")
            if message_type == "http.disconnect":
                return
            if message_type != "http.request":
                continue
            chunk = message.get("body", b"")
            if isinstance(chunk, bytes):
                body += chunk
                if len(body) > self._max_bytes:
                    await self._send_too_large(scope, receive, send)
                    return
            if not message.get("more_body", False):
                break

        buffered_body = bytes(body)
        replayed = False

        async def replay_receive() -> Message:
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": buffered_body, "more_body": False}
            return await receive()

        await self._app(scope, replay_receive, send)

    async def _send_too_large(self, scope: Scope, receive: Receive, send: Send) -> None:
        response = error_response(
            413,
            "request_too_large",
            f"request body exceeds the {self._max_bytes}-byte limit",
        )
        await response(scope, receive, send)
