"""Typed application errors aligned with PRD §3 failure codes."""
from __future__ import annotations

from enum import Enum
from typing import Any

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse


class ErrorCode(str, Enum):
    DIET_CONFLICT = "DIET_CONFLICT"
    ALLERGEN_CONFLICT = "ALLERGEN_CONFLICT"
    CLOSED = "CLOSED"
    BUDGET_EXCEEDED = "BUDGET_EXCEEDED"
    STALE_CART = "STALE_CART"
    INVALID_CONFIRMATION = "INVALID_CONFIRMATION"
    SECOND_CONFIRMATION_REQUIRED = "SECOND_CONFIRMATION_REQUIRED"
    NOT_FOUND = "NOT_FOUND"
    NOT_CANCELLABLE = "NOT_CANCELLABLE"
    RESTAURANT_CONFLICT = "RESTAURANT_CONFLICT"
    CITY_MISMATCH = "CITY_MISMATCH"
    VALIDATION_ERROR = "VALIDATION_ERROR"
    UNAUTHORIZED = "UNAUTHORIZED"
    FORBIDDEN = "FORBIDDEN"
    CONFLICT = "CONFLICT"
    RATE_LIMITED = "RATE_LIMITED"
    SERVICE_UNAVAILABLE = "SERVICE_UNAVAILABLE"


class AppError(Exception):
    """Domain/service error convertible to both HTTP responses and MCP tool results."""

    def __init__(
        self,
        code: ErrorCode | str,
        message: str,
        *,
        status_code: int = 400,
        alternatives: list[dict[str, Any]] | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code.value if isinstance(code, ErrorCode) else str(code)
        self.message = message
        self.status_code = status_code
        self.alternatives = alternatives or []
        self.details = details or {}

    def to_payload(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "ok": False,
            "code": self.code,
            "message": self.message,
        }
        if self.alternatives:
            payload["alternatives"] = self.alternatives
        if self.details:
            payload["details"] = self.details
        return payload


async def app_error_handler(_request: Request, exc: AppError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content=exc.to_payload())


async def http_exception_handler(_request: Request, exc: HTTPException) -> JSONResponse:
    detail = exc.detail
    if isinstance(detail, dict) and "code" in detail and "message" in detail:
        return JSONResponse(status_code=exc.status_code, content=detail, headers=exc.headers)
    code = ErrorCode.UNAUTHORIZED.value if exc.status_code == 401 else (
        ErrorCode.NOT_FOUND.value if exc.status_code == 404 else ErrorCode.VALIDATION_ERROR.value
    )
    return JSONResponse(
        status_code=exc.status_code,
        content={"ok": False, "code": code, "message": str(detail)},
        headers=exc.headers,
    )
