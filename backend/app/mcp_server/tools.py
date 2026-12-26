"""Exactly 8 typed MCP tool definitions and thin wrappers over guarded services."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from typing import Any

from mcp import types
from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.db import session_scope
from backend.app.core.errors import AppError, ErrorCode
from backend.app.mcp_server.auth import current_mcp_user_id
from backend.app.models.user import User
from backend.app.schemas.cart import AddToCartInput, CartResponse
from backend.app.schemas.catalogue import (
    GetMenuInput,
    GetMenuOutput,
    SearchRestaurantsInput,
    SearchRestaurantsOutput,
)
from backend.app.schemas.checkout import (
    CancelOrderInput,
    CancelOrderOutput,
    PlaceOrderInput,
    PlaceOrderOutput,
    PreviewOrderInput,
    PreviewOrderOutput,
    TrackOrderInput,
    TrackOrderOutput,
)
from backend.app.schemas.tools import ToolErrorPayload, ViewCartInput
from backend.app.services import cart as cart_service
from backend.app.services import catalogue as catalogue_service
from backend.app.services import checkout as checkout_service
from backend.app.services import orders as orders_service

ToolHandler = Callable[[AsyncSession, User, Any], Awaitable[BaseModel]]

REQUIRED_TOOL_NAMES: tuple[str, ...] = (
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
)


def _clean_json_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Return a clean JSON Schema dict with top-level object type."""
    result = dict(schema)
    result.setdefault("type", "object")
    return result


def _ok_result(model: BaseModel) -> types.CallToolResult:
    payload = model.model_dump(mode="json")
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))],
        structuredContent=payload,
        isError=False,
    )


def _error_result(
    code: str,
    message: str,
    *,
    alternatives: list[dict[str, Any]] | None = None,
    confirmation_id: str | None = None,
    expires_at: str | None = None,
    total: int | None = None,
    requires_second_confirmation: bool = False,
) -> types.CallToolResult:
    err = ToolErrorPayload(
        ok=False,
        code=code,
        message=message,
        summary=message,
        alternatives=alternatives or [],
        confirmation_id=confirmation_id,
        expires_at=expires_at,
        total=total,
        requires_second_confirmation=requires_second_confirmation,
    )
    payload = err.model_dump(mode="json")
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))],
        structuredContent=payload,
        isError=True,
    )


async def _handle_search_restaurants(
    db: AsyncSession, user: User, inp: SearchRestaurantsInput
) -> BaseModel:
    return await catalogue_service.search_restaurants(db, user, inp)


async def _handle_get_menu(
    db: AsyncSession, user: User, inp: GetMenuInput
) -> BaseModel:
    return await catalogue_service.get_menu(db, user, inp)


async def _handle_add_to_cart(
    db: AsyncSession, user: User, inp: AddToCartInput
) -> BaseModel:
    return await cart_service.mutate_cart(db, user, inp)


async def _handle_view_cart(
    db: AsyncSession, user: User, _inp: ViewCartInput
) -> BaseModel:
    return await cart_service.view_cart(db, user)


async def _handle_preview_order(
    db: AsyncSession, user: User, inp: PreviewOrderInput
) -> BaseModel:
    return await checkout_service.preview_order(db, user, inp)


async def _handle_place_order(
    db: AsyncSession, user: User, inp: PlaceOrderInput
) -> BaseModel:
    return await checkout_service.place_order(db, user, inp)


async def _handle_track_order(
    db: AsyncSession, user: User, inp: TrackOrderInput
) -> BaseModel:
    return await orders_service.track_order(db, user, inp.order_id)


async def _handle_cancel_order(
    db: AsyncSession, user: User, inp: CancelOrderInput
) -> BaseModel:
    return await orders_service.cancel_order(db, user, inp.order_id)


_TOOL_REGISTRY: dict[
    str,
    tuple[str, type[BaseModel], type[BaseModel], ToolHandler],
] = {
    "search_restaurants": (
        (
            "Search open restaurants in the authenticated user's city. A restaurant matches "
            "only if a single eligible dish satisfies all active diet, allergen, price, rating, "
            "spice, and ETA filters simultaneously. Descriptions are stripped for safety."
        ),
        SearchRestaurantsInput,
        SearchRestaurantsOutput,
        _handle_search_restaurants,
    ),
    "get_menu": (
        (
            "Inspect a restaurant's availability and eligible dishes using original catalogue IDs. "
            "Respects is_open, user city, diet, and saved plus request allergen exclusions."
        ),
        GetMenuInput,
        GetMenuOutput,
        _handle_get_menu,
    ),
    "add_to_cart": (
        (
            "Mutate the authenticated user's single-restaurant cart. Supports action='add' "
            "(default), 'set_quantity', 'remove', 'clear', and 'swap' (requires "
            "replacement_dish_id). Enforces diet, allergen, open status, positive integer "
            "quantities, optimistic version checks, idempotent request_id, and inclusive "
            "whole-cart budget caps."
        ),
        AddToCartInput,
        CartResponse,
        _handle_add_to_cart,
    ),
    "view_cart": (
        (
            "Read the authenticated user's authoritative cart items, server-computed total, "
            "remaining budget, ETA, cart version, and any items flagged invalid after profile edits."
        ),
        ViewCartInput,
        CartResponse,
        _handle_view_cart,
    ),
    "preview_order": (
        (
            "Validate the cart and generate a short-lived itemized order preview bound to the "
            "current cart version, profile version, prices, and budget cap. Returns an opaque "
            "confirmation_id required for place_order."
        ),
        PreviewOrderInput,
        PreviewOrderOutput,
        _handle_preview_order,
    ),
    "place_order": (
        (
            "Redeem a valid confirmation_id to place an order atomically. Orders at ₹2,000 or "
            "below place on stage 1; orders above ₹2,000 consume the stage-1 ID, create zero "
            "orders, and return SECOND_CONFIRMATION_REQUIRED with a fresh stage-2 confirmation_id."
        ),
        PlaceOrderInput,
        PlaceOrderOutput,
        _handle_place_order,
    ),
    "track_order": (
        (
            "Fetch deterministic simulated order status (PLACED 0s, ACCEPTED 10s, PREPARING 20s, "
            "OUT_FOR_DELIVERY 40s, DELIVERED 60s, or CANCELLED), timestamps, and cancellability."
        ),
        TrackOrderInput,
        TrackOrderOutput,
        _handle_track_order,
    ),
    "cancel_order": (
        (
            "Cancel an order owned by the authenticated user if and only if it is still in "
            "PLACED or ACCEPTED (<20s from placement). Atomic inside a database transaction."
        ),
        CancelOrderInput,
        CancelOrderOutput,
        _handle_cancel_order,
    ),
}


def build_tool_list() -> list[types.Tool]:
    """Return the exact 8 MCP Tool descriptors with typed JSON input/output schemas."""
    tools: list[types.Tool] = []
    for name in REQUIRED_TOOL_NAMES:
        description, input_model, output_model, _handler = _TOOL_REGISTRY[name]
        tools.append(
            types.Tool(
                name=name,
                description=description,
                inputSchema=_clean_json_schema(input_model.model_json_schema()),
                outputSchema=_clean_json_schema(output_model.model_json_schema()),
            )
        )
    return tools


async def dispatch_tool_call(
    name: str,
    arguments: dict[str, Any] | None,
) -> types.CallToolResult:
    """Validate inputs, load authenticated user from context, and run guarded service."""
    entry = _TOOL_REGISTRY.get(name)
    if entry is None:
        return _error_result(
            ErrorCode.NOT_FOUND.value,
            f"Unknown tool '{name}'. Available tools: {', '.join(REQUIRED_TOOL_NAMES)}.",
        )

    _description, input_model, _output_model, handler = entry

    user_id = current_mcp_user_id.get()
    if user_id is None:
        return _error_result(
            ErrorCode.UNAUTHORIZED.value,
            "Authentication required.",
        )

    raw_args = arguments if isinstance(arguments, dict) else {}
    try:
        validated_input = input_model.model_validate(raw_args)
    except ValidationError as exc:
        return _error_result(
            ErrorCode.VALIDATION_ERROR.value,
            f"Invalid arguments for '{name}': {exc.errors()[0].get('msg', str(exc))}",
        )

    try:
        async with session_scope() as db:
            user_res = await db.execute(select(User).where(User.id == user_id))
            user = user_res.scalar_one_or_none()
            if user is None:
                return _error_result(
                    ErrorCode.UNAUTHORIZED.value,
                    "Authentication identity not found.",
                )
            output = await handler(db, user, validated_input)
    except AppError as exc:
        return _error_result(
            exc.code,
            exc.message,
            alternatives=exc.alternatives,
        )

    # Second-stage challenge returns structured payload with ok=False and isError=True
    if isinstance(output, PlaceOrderOutput) and output.requires_second_confirmation:
        payload = output.model_dump(mode="json")
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))],
            structuredContent=payload,
            isError=True,
        )

    return _ok_result(output)
