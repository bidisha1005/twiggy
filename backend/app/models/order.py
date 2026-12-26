"""Simulated Order model with unique final_confirmation_id constraint."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.core.db import Base, PortableJSON


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (
        CheckConstraint("total_amount > 0", name="ck_orders_total_positive"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    restaurant_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("restaurants.id", ondelete="RESTRICT"),
        nullable=False,
    )
    # UNIQUE constraint enforces replay/concurrency safety at the database layer.
    final_confirmation_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("confirmations.id", ondelete="RESTRICT"),
        nullable=False,
        unique=True,
    )
    snapshot: Mapped[dict[str, Any]] = mapped_column(PortableJSON, nullable=False)
    total_amount: Mapped[int] = mapped_column(Integer, nullable=False)
    placed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, index=True
    )
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
