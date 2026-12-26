"""Low-risk operational middleware for the NovelClaw web portal."""

from __future__ import annotations

import re
import uuid
from typing import Any, Awaitable, Callable, MutableMapping

from starlette.datastructures import MutableHeaders


_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "SAMEORIGIN",
    "Referrer-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}


def normalize_request_id(value: object) -> str:
    """Keep a safe caller-provided ID or generate a fresh correlation ID."""

    candidate = str(value or "").strip()
    if _REQUEST_ID_RE.fullmatch(candidate):
        return candidate
    return f"req-{uuid.uuid4().hex}"


class OperationalMiddleware:
    """Attach request IDs and baseline security headers to HTTP responses."""

    def __init__(self, app: Callable[..., Awaitable[None]]):
        self.app = app

    async def __call__(self, scope: MutableMapping[str, Any], receive: Callable[..., Awaitable[Any]], send: Callable[..., Awaitable[None]]) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        request_id = normalize_request_id(
            next((value.decode("latin-1") for key, value in scope.get("headers", []) if key.lower() == b"x-request-id"), "")
        )
        state = scope.setdefault("state", {})
        if isinstance(state, MutableMapping):
            state["request_id"] = request_id

        async def send_with_headers(message: MutableMapping[str, Any]) -> None:
            if message.get("type") == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["X-Request-ID"] = request_id
                for key, value in _SECURITY_HEADERS.items():
                    if key not in headers:
                        headers[key] = value
            await send(message)

        await self.app(scope, receive, send_with_headers)


__all__ = ["OperationalMiddleware", "normalize_request_id"]
