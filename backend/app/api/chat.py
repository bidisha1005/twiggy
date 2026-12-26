"""SSE streaming chat route for Twiggy Genie (POST /api/chat/stream)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Literal

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.agent.groq_client import GroqClient
from backend.app.agent.mcp_client import StreamableHTTPMCPClient
from backend.app.agent.orchestrator import AgentOrchestrator, QuickAction
from backend.app.agent.state import (
    get_or_create_conversation,
    invalidate_pending_confirmations,
    persist_conversation,
)
from backend.app.core.auth import (
    create_access_token,
    extract_bearer_token,
    get_current_user,
)
from backend.app.core.config import get_settings
from backend.app.core.db import get_db
from backend.app.core.errors import AppError, ErrorCode
from backend.app.models.user import User

router = APIRouter(prefix="/api/chat", tags=["chat"])


class QuickActionRequest(BaseModel):
    type: Literal[
        "add",
        "set_quantity",
        "remove",
        "clear",
        "swap",
        "confirm",
        "reject",
        "preview",
        "view_cart",
        "track_order",
        "cancel_order",
    ]
    dish_id: str | None = None
    replacement_dish_id: str | None = None
    quantity: int | None = None
    expected_version: int | None = None
    max_total: int | None = None
    request_id: str | None = None
    confirmation_id: str | None = None
    order_id: str | None = None
    replace_cart: bool | None = None


class ChatStreamRequest(BaseModel):
    message: str | None = Field(default=None, max_length=2000)
    conversation_id: str | None = Field(default=None, max_length=64)
    action: QuickActionRequest | None = None


def _profile_dict(user: User) -> dict[str, object]:
    """Safe user profile subset for the agent (excludes email, password_hash, address, coords)."""
    return {
        "city": user.city,
        "diet": user.diet,
        "allergens": list(user.allergens or []),
        "budget": user.budget,
        "location_is_estimated": bool(user.location_is_estimated),
    }


def build_default_orchestrator(
    *,
    bearer_token: str,
    db: AsyncSession,
    user: User,
    conv_holder: list[object],
) -> AgentOrchestrator:
    settings = get_settings()
    llm = GroqClient(
        api_key=settings.groq_api_key,
        model=settings.groq_model,
        temperature=0.1,
    )
    mcp_client = StreamableHTTPMCPClient(
        mcp_url=settings.mcp_internal_url,
        bearer_token=bearer_token,
    )

    async def _invalidate() -> int:
        return await invalidate_pending_confirmations(db, user.id)

    async def _persist() -> None:
        if conv_holder:
            await persist_conversation(db, conv_holder[0])  # type: ignore[arg-type]

    return AgentOrchestrator(
        llm=llm,
        mcp_client=mcp_client,
        invalidate_confirmations=_invalidate,
        persist_state=_persist,
    )


@router.post("/stream")
async def stream_chat(
    body: ChatStreamRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    """Stream Genie assistant response and sanitized tool activity as Server-Sent Events."""
    if not body.action and not (body.message and body.message.strip()):
        raise AppError(
            ErrorCode.VALIDATION_ERROR,
            "Either 'message' or 'action' is required.",
            status_code=400,
        )

    conv = await get_or_create_conversation(db, user.id, body.conversation_id)
    await db.commit()
    await db.refresh(conv)

    # Bridge browser cookie session to a short-lived scoped JWT for internal /mcp calls.
    # This token is NEVER passed to Groq.
    incoming_bearer = extract_bearer_token(request.headers.get("authorization"))
    scoped_bearer = incoming_bearer or create_access_token(user, ttl_seconds=300)

    quick_action = (
        QuickAction(**body.action.model_dump()) if body.action is not None else None
    )
    orchestrator = build_default_orchestrator(
        bearer_token=scoped_bearer,
        db=db,
        user=user,
        conv_holder=[conv],
    )
    profile = _profile_dict(user)

    async def _event_stream() -> AsyncIterator[str]:
        try:
            async for event in orchestrator.run_turn(
                conv=conv,
                profile=profile,
                user_message=body.message,
                quick_action=quick_action,
            ):
                if await request.is_disconnected():
                    break
                yield event.format_sse()
        finally:
            await orchestrator.mcp_client.aclose()

    return StreamingResponse(
        _event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
