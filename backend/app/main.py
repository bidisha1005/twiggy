"""FastAPI entrypoint: lifespan, REST API, exact /mcp mount, and SPA fallback."""
from __future__ import annotations

import logging
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.types import ASGIApp, Receive, Scope, Send

from backend.app.api import auth, eval as eval_api, health, profile
from backend.app.core.config import get_settings
from backend.app.core.db import dispose_engine
from backend.app.core.errors import (
    AppError,
    ErrorCode,
    app_error_handler,
    http_exception_handler,
)

logger = logging.getLogger(__name__)


def _load_optional_router(module_path: str) -> Any | None:
    try:
        module = __import__(module_path, fromlist=["router"])
        return getattr(module, "router", None)
    except ImportError:
        return None


def _load_mcp_server() -> tuple[ASGIApp | None, Any | None]:
    """Load official Streamable HTTP MCP ASGI app if implemented."""
    try:
        module = __import__(
            "backend.app.mcp_server.server",
            fromlist=["mcp_asgi_app", "create_mcp_app", "mcp_lifespan", "mcp_session_manager"],
        )
    except ImportError:
        return None, None

    mcp_app = getattr(module, "mcp_asgi_app", None)
    if mcp_app is None and hasattr(module, "create_mcp_app"):
        mcp_app = module.create_mcp_app()

    lifespan_cm = getattr(module, "mcp_lifespan", None)
    if lifespan_cm is None:
        session_mgr = getattr(module, "mcp_session_manager", None)
        if session_mgr is not None and hasattr(session_mgr, "run"):
            lifespan_cm = session_mgr.run
    return mcp_app, lifespan_cm


class ExactMCPMountMiddleware:
    """Route exact /mcp requests directly to the MCP ASGI app without trailing-slash redirects."""

    def __init__(self, app: ASGIApp, mcp_app: ASGIApp) -> None:
        self.app = app
        self.mcp_app = mcp_app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope.get("path") == "/mcp":
            await self.mcp_app(scope, receive, send)
            return
        await self.app(scope, receive, send)


def create_app() -> FastAPI:
    settings = get_settings()
    mcp_app, mcp_lifespan = _load_mcp_server()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        async with AsyncExitStack() as stack:
            if mcp_lifespan is not None:
                await stack.enter_async_context(mcp_lifespan())
            try:
                yield
            finally:
                await dispose_engine()

    app = FastAPI(
        title="Twiggy Genie API",
        version="1.0.0",
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
        lifespan=lifespan,
    )

    app.add_exception_handler(AppError, app_error_handler)  # type: ignore[arg-type]
    app.add_exception_handler(HTTPException, http_exception_handler)  # type: ignore[arg-type]

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "Accept",
            settings.csrf_header_name,
            "Mcp-Session-Id",
            "MCP-Protocol-Version",
        ],
        expose_headers=["Mcp-Session-Id"],
    )

    # Core routes
    app.include_router(health.router)
    app.include_router(eval_api.router)
    app.include_router(auth.router)
    app.include_router(profile.router)

    # Optional phase routers (mounted cleanly when modules exist)
    for mod in ("backend.app.api.commerce", "backend.app.api.chat"):
        router = _load_optional_router(mod)
        if router is not None:
            app.include_router(router)
        else:
            logger.info("Optional router not yet present: %s", mod)

    # Mount exact /mcp before SPA fallback with zero trailing-slash redirects.
    if mcp_app is not None:
        app.add_middleware(ExactMCPMountMiddleware, mcp_app=mcp_app)
    else:
        @app.api_route(
            "/mcp",
            methods=["GET", "POST", "DELETE", "OPTIONS"],
            include_in_schema=False,
        )
        async def mcp_placeholder(request: Request) -> JSONResponse:
            auth_header = request.headers.get("authorization", "")
            if not auth_header.lower().startswith("bearer ") or not auth_header[7:].strip():
                return JSONResponse(
                    status_code=401,
                    content={
                        "ok": False,
                        "code": ErrorCode.UNAUTHORIZED.value,
                        "message": "Authorization: Bearer <token> is required.",
                    },
                )
            return JSONResponse(
                status_code=503,
                content={
                    "ok": False,
                    "code": ErrorCode.SERVICE_UNAVAILABLE.value,
                    "message": "MCP server is not yet initialized.",
                },
            )

    # Unknown API paths must return JSON 404, never SPA HTML.
    @app.api_route(
        "/api/{rest_of_path:path}",
        methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        include_in_schema=False,
    )
    async def api_not_found(rest_of_path: str) -> JSONResponse:
        return JSONResponse(
            status_code=404,
            content={
                "ok": False,
                "code": ErrorCode.NOT_FOUND.value,
                "message": f"API route '/api/{rest_of_path}' not found.",
            },
        )

    dist_dir = Path(settings.frontend_dist_dir)
    assets_dir = dist_dir / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    index_file = dist_dir / "index.html"

    @app.get("/", include_in_schema=False)
    async def spa_root():
        if index_file.is_file():
            return FileResponse(str(index_file), media_type="text/html")
        return HTMLResponse(
            content=(
                "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
                "<title>Twiggy Genie</title></head>"
                "<body><main><h1>Twiggy Genie</h1>"
                "<p>Frontend bundle not built yet. Run <code>make build</code>.</p>"
                "</main></body></html>"
            ),
            status_code=200,
        )

    @app.get("/{full_path:path}", include_in_schema=False)
    async def spa_fallback(full_path: str):
        if full_path.startswith("api/") or full_path == "api" or full_path == "mcp":
            return JSONResponse(
                status_code=404,
                content={
                    "ok": False,
                    "code": ErrorCode.NOT_FOUND.value,
                    "message": "Resource not found.",
                },
            )
        candidate = (dist_dir / full_path).resolve()
        if (
            index_file.is_file()
            and candidate.is_file()
            and str(candidate).startswith(str(dist_dir.resolve()))
        ):
            return FileResponse(str(candidate))
        if index_file.is_file():
            return FileResponse(str(index_file), media_type="text/html")
        return HTMLResponse(
            content=(
                "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
                "<title>Twiggy Genie</title></head>"
                "<body><main><h1>Twiggy Genie</h1>"
                "<p>Frontend bundle not built yet. Run <code>make build</code>.</p>"
                "</main></body></html>"
            ),
            status_code=200,
        )

    return app


app = create_app()
