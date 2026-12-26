"""ASGI bearer-token authentication middleware and request context for /mcp."""

from __future__ import annotations

import json
import uuid
from contextvars import ContextVar

from starlette.types import ASGIApp, Receive, Scope, Send

from backend.app.core.auth import extract_bearer_token, verify_access_token
from backend.app.core.db import session_scope
from backend.app.core.errors import AppError, ErrorCode

current_mcp_user_id: ContextVar[uuid.UUID | None] = ContextVar(
    "current_mcp_user_id",
    default=None,
)


def _get_header(scope: Scope, target: bytes) -> str | None:
    for name, value in scope.get("headers") or []:
        if name.lower() == target:
            return value.decode("latin-1")
    return None


async def _send_json_error(send: Send, status_code: int, code: str, message: str) -> None:
    body = json.dumps(
        {"ok": False, "code": code, "message": message},
        separators=(",", ":"),
    ).encode("utf-8")
    headers = [
        (b"content-type", b"application/json"),
        (b"content-length", str(len(body)).encode("ascii")),
    ]
    if status_code == 401:
        headers.append((b"www-authenticate", b'Bearer realm="twiggy-mcp"'))
    await send(
        {
            "type": "http.response.start",
            "status": status_code,
            "headers": headers,
        }
    )
    await send(
        {
            "type": "http.response.body",
            "body": body,
            "more_body": False,
        }
    )


class MCPBearerAuthMiddleware:
    """Reject missing/invalid/expired/revoked bearer tokens with HTTP 401 before MCP."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        auth_header = _get_header(scope, b"authorization")
        token = extract_bearer_token(auth_header)
        if not token:
            await _send_json_error(
                send,
                401,
                ErrorCode.UNAUTHORIZED.value,
                "Authorization: Bearer <token> is required for /mcp.",
            )
            return

        try:
            async with session_scope() as db:
                user = await verify_access_token(db, token)
                user_id = user.id
        except AppError as exc:
            await _send_json_error(
                send,
                exc.status_code,
                exc.code,
                exc.message,
            )
            return
        except Exception:
            await _send_json_error(
                send,
                401,
                ErrorCode.UNAUTHORIZED.value,
                "Invalid authentication credentials.",
            )
            return

        ctx_token = current_mcp_user_id.set(user_id)
        try:
            await self.app(scope, receive, send)
        finally:
            current_mcp_user_id.reset(ctx_token)
