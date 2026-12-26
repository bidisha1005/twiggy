"""Persistent per-user Conversation state model for Genie agent."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.core.db import Base, PortableJSON


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Conversation(Base):
    __tablename__ = "conversations"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    messages: Mapped[list[dict[str, Any]]] = mapped_column(PortableJSON, nullable=False, default=list)
    selected_dish_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    last_recommendations: Mapped[list[str]] = mapped_column(PortableJSON, nullable=False, default=list)
    active_constraints: Mapped[dict[str, Any]] = mapped_column(
        PortableJSON, nullable=False, default=dict
    )
    pending_question: Mapped[str | None] = mapped_column(Text, nullable=True)
    active_preview_confirmation_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    active_preview_stage: Mapped[int | None] = mapped_column(Integer, nullable=True)
    active_preview_total: Mapped[int | None] = mapped_column(Integer, nullable=True)
    active_preview_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    active_order_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )
