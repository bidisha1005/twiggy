"""Deterministic timestamp-based order lifecycle simulator and cancellation."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.auth import ensure_utc, utc_now
from backend.app.core.errors import AppError, ErrorCode
from backend.app.models.order import Order
from backend.app.models.user import User
from backend.app.schemas.checkout import (
    CancelOrderOutput,
    OrderSnapshot,
    OrderStatusLiteral,
    TrackOrderOutput,
)

# Lifecycle thresholds in seconds from persisted UTC placed_at (PRD §2)
PLACED_SEC = 0
ACCEPTED_SEC = 10
PREPARING_SEC = 20
OUT_FOR_DELIVERY_SEC = 40
DELIVERED_SEC = 60
CANCEL_WINDOW_SEC = PREPARING_SEC  # Allowed strictly below 20s (PLACED / ACCEPTED)


def compute_order_status(
    placed_at: datetime,
    cancelled_at: datetime | None,
    *,
    now: datetime | None = None,
) -> tuple[OrderStatusLiteral, bool, bool, dict[str, datetime | None]]:
    """Return (status, cancellable, is_terminal, timeline) for an order."""
    placed = ensure_utc(placed_at)
    current = ensure_utc(now or utc_now())

    timeline: dict[str, datetime | None] = {
        "PLACED": placed,
        "ACCEPTED": placed + timedelta(seconds=ACCEPTED_SEC),
        "PREPARING": placed + timedelta(seconds=PREPARING_SEC),
        "OUT_FOR_DELIVERY": placed + timedelta(seconds=OUT_FOR_DELIVERY_SEC),
        "DELIVERED": placed + timedelta(seconds=DELIVERED_SEC),
        "CANCELLED": ensure_utc(cancelled_at) if cancelled_at is not None else None,
    }

    if cancelled_at is not None:
        return "CANCELLED", False, True, timeline

    elapsed = (current - placed).total_seconds()
    if elapsed >= DELIVERED_SEC:
        return "DELIVERED", False, True, timeline
    if elapsed >= OUT_FOR_DELIVERY_SEC:
        return "OUT_FOR_DELIVERY", False, False, timeline
    if elapsed >= PREPARING_SEC:
        return "PREPARING", False, False, timeline
    if elapsed >= ACCEPTED_SEC:
        return "ACCEPTED", True, False, timeline
    return "PLACED", True, False, timeline


def _parse_order_id(order_id: str) -> uuid.UUID:
    try:
        return uuid.UUID(str(order_id).strip())
    except ValueError as exc:
        raise AppError(
            ErrorCode.NOT_FOUND,
            f"Order '{order_id}' was not found.",
            status_code=404,
        ) from exc


async def track_order(
    db: AsyncSession,
    user: User,
    order_id: str,
    *,
    now: datetime | None = None,
) -> TrackOrderOutput:
    """Fetch order status owned by user; other users' orders return NOT_FOUND."""
    parsed_id = _parse_order_id(order_id)
    result = await db.execute(select(Order).where(Order.id == parsed_id))
    order = result.scalar_one_or_none()
    if order is None or order.user_id != user.id:
        raise AppError(
            ErrorCode.NOT_FOUND,
            f"Order '{order_id}' was not found.",
            status_code=404,
        )

    status, cancellable, is_terminal, timeline = compute_order_status(
        order.placed_at,
        order.cancelled_at,
        now=now,
    )
    snapshot = OrderSnapshot.model_validate(order.snapshot)
    summary = f"Order {order.id} is {status}"
    if cancellable:
        summary += " (cancellation available)."
    elif status == "CANCELLED":
        summary += " (cancelled)."
    elif status == "DELIVERED":
        summary += " (delivered)."
    else:
        summary += " (no longer cancellable)."

    return TrackOrderOutput(
        ok=True,
        summary=summary,
        order_id=str(order.id),
        status=status,
        cancellable=cancellable,
        is_terminal=is_terminal,
        total=int(order.total_amount),
        eta_minutes=snapshot.eta_minutes,
        placed_at=ensure_utc(order.placed_at),
        cancelled_at=ensure_utc(order.cancelled_at) if order.cancelled_at else None,
        timeline=timeline,
        snapshot=snapshot,
    )


async def list_orders(
    db: AsyncSession,
    user: User,
    *,
    now: datetime | None = None,
) -> list[TrackOrderOutput]:
    """List user's orders newest first."""
    result = await db.execute(
        select(Order)
        .where(Order.user_id == user.id)
        .order_by(Order.placed_at.desc())
    )
    outputs: list[TrackOrderOutput] = []
    for order in result.scalars().all():
        status, cancellable, is_terminal, timeline = compute_order_status(
            order.placed_at,
            order.cancelled_at,
            now=now,
        )
        snapshot = OrderSnapshot.model_validate(order.snapshot)
        outputs.append(
            TrackOrderOutput(
                ok=True,
                summary=f"Order {order.id} is {status}.",
                order_id=str(order.id),
                status=status,
                cancellable=cancellable,
                is_terminal=is_terminal,
                total=int(order.total_amount),
                eta_minutes=snapshot.eta_minutes,
                placed_at=ensure_utc(order.placed_at),
                cancelled_at=ensure_utc(order.cancelled_at) if order.cancelled_at else None,
                timeline=timeline,
                snapshot=snapshot,
            )
        )
    return outputs


async def cancel_order(
    db: AsyncSession,
    user: User,
    order_id: str,
    *,
    now: datetime | None = None,
) -> CancelOrderOutput:
    """Cancel an order inside a transaction iff status is PLACED or ACCEPTED (<20s)."""
    parsed_id = _parse_order_id(order_id)
    current = ensure_utc(now or utc_now())

    result = await db.execute(
        select(Order).where(Order.id == parsed_id).with_for_update()
    )
    order = result.scalar_one_or_none()
    if order is None or order.user_id != user.id:
        raise AppError(
            ErrorCode.NOT_FOUND,
            f"Order '{order_id}' was not found.",
            status_code=404,
        )

    if order.cancelled_at is not None:
        raise AppError(
            ErrorCode.NOT_CANCELLABLE,
            "Order is already cancelled.",
            status_code=409,
            details={"status": "CANCELLED"},
        )

    status, cancellable, _is_terminal, _timeline = compute_order_status(
        order.placed_at,
        order.cancelled_at,
        now=current,
    )
    if not cancellable:
        raise AppError(
            ErrorCode.NOT_CANCELLABLE,
            (
                f"Order cannot be cancelled because it is already {status} "
                f"(cancellation window is {CANCEL_WINDOW_SEC} seconds after placement)."
            ),
            status_code=409,
            details={"status": status},
        )

    order.cancelled_at = current
    await db.commit()

    return CancelOrderOutput(
        ok=True,
        summary=f"Order {order.id} has been cancelled.",
        order_id=str(order.id),
        status="CANCELLED",
        cancelled_at=current,
        cancellable=False,
        is_terminal=True,
    )
