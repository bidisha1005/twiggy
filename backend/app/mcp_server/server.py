"""Official MCP Python SDK Streamable HTTP server mounted at exact /mcp."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from urllib.parse import urlparse

from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecuritySettings
from starlette.types import ASGIApp, Receive, Scope, Send

from backend.app.core.config import get_settings
from backend.app.mcp_server.auth import MCPBearerAuthMiddleware
from backend.app.mcp_server.tools import build_tool_list, dispatch_tool_call


def _build_transport_security() -> TransportSecuritySettings:
    """Allow loopback, testserver, and configured PUBLIC_BASE_URL host for Streamable HTTP."""
    settings = get_settings()
    allowed_hosts: list[str] = [
        "127.0.0.1",
        "127.0.0.1:*",
        "localhost",
        "localhost:*",
        "testserver",
        "testserver:*",
    ]
    allowed_origins: list[str] = []

    parsed = urlparse(settings.public_base_url)
    if parsed.netloc and parsed.netloc not in allowed_hosts:
        allowed_hosts.append(parsed.netloc)
    if parsed.hostname and parsed.hostname not in allowed_hosts:
        allowed_hosts.append(parsed.hostname)
        allowed_hosts.append(f"{parsed.hostname}:*")
    for origin in settings.allowed_origins:
        if origin not in allowed_origins:
            allowed_origins.append(origin)

    return TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=allowed_hosts,
        allowed_origins=allowed_origins,
    )


def _create_lowlevel_server() -> Server:
    server = Server(
        name="twiggy-commerce",
        version="1.0.0",
        instructions=(
            "Twiggy Genie commerce MCP server exposing 8 guarded tools. "
            "All dietary, allergen, availability, budget, and two-stage approval "
            "rules are enforced server-side."
        ),
    )

    @server.list_tools()
    async def list_tools() -> list[types.Tool]:
        return build_tool_list()

    @server.call_tool(validate_input=False)
    async def call_tool(
        name: str,
        arguments: dict[str, Any],
    ) -> types.CallToolResult:
        return await dispatch_tool_call(name, arguments)

    return server


class _SessionManagerASGI:
    """ASGI adapter delegating directly to the active StreamableHTTPSessionManager."""

    def __init__(self, manager: StreamableHTTPSessionManager | None = None) -> None:
        self._explicit_manager = manager

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        mgr = self._explicit_manager or _active_session_manager or mcp_session_manager
        await mgr.handle_request(scope, receive, send)


def _new_session_manager() -> StreamableHTTPSessionManager:
    return StreamableHTTPSessionManager(
        app=mcp_lowlevel_server,
        json_response=False,
        stateless=True,
        security_settings=_build_transport_security(),
    )


mcp_lowlevel_server = _create_lowlevel_server()
mcp_session_manager = _new_session_manager()
_active_session_manager: StreamableHTTPSessionManager | None = None


def create_mcp_app(
    session_manager: StreamableHTTPSessionManager | None = None,
) -> ASGIApp:
    """Build the authenticated Streamable HTTP ASGI app for exact /mcp mount."""
    return MCPBearerAuthMiddleware(_SessionManagerASGI(session_manager))


@asynccontextmanager
async def mcp_lifespan() -> AsyncIterator[None]:
    """Start and cleanly stop the MCP StreamableHTTPSessionManager task group.

    Creates a fresh manager on each lifespan entry so repeated FastAPI test
    lifespans in one process never trip SDK single-run guards.
    """
    global _active_session_manager
    mgr = _new_session_manager()
    _active_session_manager = mgr
    try:
        async with mgr.run():
            yield
    finally:
        _active_session_manager = None


mcp_asgi_app: ASGIApp = create_mcp_app()

__all__ = [
    "create_mcp_app",
    "mcp_asgi_app",
    "mcp_lifespan",
    "mcp_lowlevel_server",
    "mcp_session_manager",
]
