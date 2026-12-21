"""Transport-level auth for the MCP endpoint.

The tools already resolve the user from the bearer token, but a request with no
token should not get as far as a tool list either. This ASGI wrapper answers 401
before the MCP app sees the request.
"""
from __future__ import annotations

import json

from .auth import AuthError, decode_access_token, token_from_header

PROTECTED_PREFIX = "/mcp"


class MCPAuthMiddleware:
    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope.get("type") == "http" and scope.get("path", "").startswith(PROTECTED_PREFIX):
            headers = {key.decode().lower(): value.decode() for key, value in scope.get("headers", [])}
            try:
                decode_access_token(token_from_header(headers.get("authorization")))
            except AuthError as exc:
                body = json.dumps({"ok": False, "error": {
                    "code": "UNAUTHORIZED",
                    "message": f"MCP needs a bearer token: {exc}",
                    "hint": "POST /api/eval/token to get one, then send 'Authorization: Bearer <token>'.",
                }}).encode()
                await send({
                    "type": "http.response.start",
                    "status": 401,
                    "headers": [(b"content-type", b"application/json"),
                                (b"www-authenticate", b'Bearer realm="twiggy"'),
                                (b"content-length", str(len(body)).encode())],
                })
                await send({"type": "http.response.body", "body": body})
                return
        await self.app(scope, receive, send)
