"""Persistent bounded conversation state backed by PostgreSQL (PRD §4.1)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.agent.prompts import sanitize_for_model
from backend.app.core.errors import AppError, ErrorCode
from backend.app.models.confirmation import Confirmation
from backend.app.models.conversation import Conversation

MAX_STORED_MESSAGES = 24
MAX_MESSAGE_CHARS = 1200
MAX_STORED_RECOMMENDATIONS = 12


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_iso_dt(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str):
        try:
            raw = value.strip()
            if raw.endswith("Z"):
                raw = raw[:-1] + "+00:00"
            dt = datetime.fromisoformat(raw)
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            return None
    return None


async def get_or_create_conversation(
    db: AsyncSession,
    user_id: uuid.UUID,
    conversation_id: str | None = None,
) -> Conversation:
    """Load an owned conversation or create a new one.

    Cross-user or nonexistent explicit conversation_id raises NOT_FOUND (404),
    making other users' conversations indistinguishable from missing IDs.
    """
    if conversation_id:
        try:
            conv_uuid = uuid.UUID(str(conversation_id))
        except ValueError as exc:
            raise AppError(
                ErrorCode.NOT_FOUND,
                "Conversation not found.",
                status_code=404,
            ) from exc
        result = await db.execute(
            select(Conversation).where(
                Conversation.id == conv_uuid,
                Conversation.user_id == user_id,
            )
        )
        conv = result.scalar_one_or_none()
        if conv is None:
            raise AppError(
                ErrorCode.NOT_FOUND,
                "Conversation not found.",
                status_code=404,
            )
        return conv

    conv = Conversation(
        id=uuid.uuid4(),
        user_id=user_id,
        messages=[],
        last_recommendations=[],
        active_constraints={},
    )
    db.add(conv)
    await db.flush()
    return conv


def snapshot_state(conv: Conversation) -> dict[str, Any]:
    """Return a plain dict snapshot safe for prompts/context builders."""
    return {
        "conversation_id": str(conv.id),
        "selected_dish_id": conv.selected_dish_id,
        "last_recommendations": list(conv.last_recommendations or []),
        "active_constraints": dict(conv.active_constraints or {}),
        "pending_question": conv.pending_question,
        "active_preview_confirmation_id": conv.active_preview_confirmation_id,
        "active_preview_stage": conv.active_preview_stage,
        "active_preview_total": conv.active_preview_total,
        "active_preview_expires_at": (
            conv.active_preview_expires_at.isoformat() if conv.active_preview_expires_at else None
        ),
        "active_order_id": conv.active_order_id,
    }


def append_message(conv: Conversation, role: str, content: str) -> None:
    """Append a sanitized, bounded message to conversation history."""
    if role not in {"user", "assistant"}:
        return
    text = (content or "").strip()
    if not text:
        return
    if len(text) > MAX_MESSAGE_CHARS:
        text = text[:MAX_MESSAGE_CHARS] + "…"
    msgs = list(conv.messages or [])
    msgs.append({"role": role, "content": text})
    if len(msgs) > MAX_STORED_MESSAGES:
        msgs = msgs[-MAX_STORED_MESSAGES:]
    conv.messages = msgs
    conv.updated_at = _utc_now()


def get_recent_messages_for_model(conv: Conversation, *, limit: int = 12) -> list[dict[str, str]]:
    """Return bounded user/assistant turns safe to send to Groq."""
    msgs = list(conv.messages or [])[-limit:]
    out: list[dict[str, str]] = []
    for item in msgs:
        if not isinstance(item, dict):
            continue
        role = item.get("role")
        content = item.get("content")
        if role in {"user", "assistant"} and isinstance(content, str) and content.strip():
            out.append({"role": role, "content": content[:MAX_MESSAGE_CHARS]})
    return out


def set_active_preview(
    conv: Conversation,
    *,
    confirmation_id: str,
    stage: int,
    total: int | None,
    expires_at: Any,
) -> None:
    conv.active_preview_confirmation_id = confirmation_id
    conv.active_preview_stage = stage
    conv.active_preview_total = total
    conv.active_preview_expires_at = _parse_iso_dt(expires_at)
    conv.updated_at = _utc_now()


def clear_active_preview(conv: Conversation) -> None:
    conv.active_preview_confirmation_id = None
    conv.active_preview_stage = None
    conv.active_preview_total = None
    conv.active_preview_expires_at = None
    conv.updated_at = _utc_now()


def update_recommendations(conv: Conversation, dish_ids: list[str]) -> None:
    deduped: list[str] = []
    for did in dish_ids:
        if isinstance(did, str) and did and did not in deduped:
            deduped.append(did)
    conv.last_recommendations = deduped[:MAX_STORED_RECOMMENDATIONS]
    if len(deduped) == 1:
        conv.selected_dish_id = deduped[0]
    conv.updated_at = _utc_now()


def update_constraints(conv: Conversation, args: dict[str, Any]) -> None:
    """Persist active search constraints across turns."""
    tracked_keys = (
        "cuisine",
        "veg",
        "min_rating",
        "max_price",
        "max_eta_minutes",
        "min_spice",
        "max_spice",
        "excluded_allergens",
        "max_total",
    )
    current = dict(conv.active_constraints or {})
    changed = False
    for key in tracked_keys:
        if key in args and args[key] is not None:
            current[key] = sanitize_for_model(args[key])
            changed = True
    if changed:
        conv.active_constraints = current
        conv.updated_at = _utc_now()


async def invalidate_pending_confirmations(db: AsyncSession, user_id: uuid.UUID) -> int:
    """Invalidate all unconsumed, uninvalidated confirmations for a user in DB.

    Commits immediately so the loopback /mcp connection never deadlocks on
    uncommitted confirmation row locks and immediately observes invalidation.
    """
    now = _utc_now()
    result = await db.execute(
        update(Confirmation)
        .where(
            Confirmation.user_id == user_id,
            Confirmation.consumed_at.is_(None),
            Confirmation.invalidated_at.is_(None),
        )
        .values(invalidated_at=now)
    )
    await db.commit()
    return int(result.rowcount or 0)


async def persist_conversation(db: AsyncSession, conv: Conversation) -> None:
    conv.updated_at = _utc_now()
    await db.commit()
    await db.refresh(conv)
