"""Two-stage checkout Confirmation model."""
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


class Confirmation(Base):
    __tablename__ = "confirmations"
    __table_args__ = (
        CheckConstraint("stage IN (1, 2)", name="ck_confirmations_stage"),
        CheckConstraint("total_amount > 0", name="ck_confirmations_total_positive"),
        CheckConstraint("cart_version >= 1", name="ck_confirmations_cart_version_positive"),
        CheckConstraint("profile_version >= 1", name="ck_confirmations_profile_version_positive"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    token_digest: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    cart_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("carts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    cart_version: Mapped[int] = mapped_column(Integer, nullable=False)
    profile_version: Mapped[int] = mapped_column(Integer, nullable=False)
    restaurant_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("restaurants.id", ondelete="RESTRICT"),
        nullable=False,
    )
    snapshot: Mapped[dict[str, Any]] = mapped_column(PortableJSON, nullable=False)
    total_amount: Mapped[int] = mapped_column(Integer, nullable=False)
    max_total_cap: Mapped[int | None] = mapped_column(Integer, nullable=True)
    stage: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    parent_confirmation_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("confirmations.id", ondelete="SET NULL"),
        nullable=True,
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    invalidated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
