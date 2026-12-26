"""Two-stage transactional checkout preview and order placement service."""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.auth import (
    ensure_utc,
    generate_confirmation_token,
    hash_confirmation_token,
    utc_now,
)
from backend.app.core.config import HIGH_VALUE_THRESHOLD_INR, get_settings
from backend.app.core.errors import AppError, ErrorCode
from backend.app.models.cart import Cart, CartItem
from backend.app.models.catalogue import Dish, Restaurant
from backend.app.models.confirmation import Confirmation
from backend.app.models.order import Order
from backend.app.models.user import User
from backend.app.schemas.checkout import (
    OrderSnapshot,
    OrderSnapshotItem,
    PlaceOrderInput,
    PlaceOrderOutput,
    PreviewOrderInput,
    PreviewOrderOutput,
)
from backend.app.services.cart import (
    get_or_create_cart,
    invalidate_outstanding_confirmations,
)
from backend.app.services.eta import compute_eta_minutes
from backend.app.services.policy import (
    check_dish_eligibility,
    effective_budget,
    normalize_dish_allergens,
    update_active_max_total,
)


async def _load_locked_cart_rows(
    db: AsyncSession,
    cart_id: object,
) -> list[tuple[CartItem, Dish, Restaurant]]:
    stmt = (
        select(CartItem, Dish, Restaurant)
        .join(Dish, CartItem.dish_id == Dish.id)
        .join(Restaurant, Dish.restaurant_id == Restaurant.id)
        .where(CartItem.cart_id == cart_id)
        .order_by(CartItem.created_at.asc(), CartItem.dish_id.asc())
    )
    result = await db.execute(stmt)
    return list(result.all())


async def preview_order(
    db: AsyncSession,
    user: User,
    inp: PreviewOrderInput,
    *,
    now: datetime | None = None,
) -> PreviewOrderOutput:
    """Validate cart and persist a stage-1 confirmation token digest (TTL 300s)."""
    settings = get_settings()
    current_time = ensure_utc(now or utc_now())

    cart = await get_or_create_cart(db, user.id, for_update=True)
    user_res = await db.execute(select(User).where(User.id == user.id))
    fresh_user = user_res.scalar_one()

    if inp.expected_version is not None and int(cart.version) != int(inp.expected_version):
        raise AppError(
            ErrorCode.STALE_CART,
            (
                f"Cart version mismatch: expected {inp.expected_version}, "
                f"current version is {cart.version}."
            ),
            status_code=409,
            details={"expected_version": inp.expected_version, "current_version": int(cart.version)},
        )

    rows = await _load_locked_cart_rows(db, cart.id)
    if not rows:
        raise AppError(
            ErrorCode.VALIDATION_ERROR,
            "Your cart is empty. Add at least one dish before previewing an order.",
            status_code=400,
        )

    primary_rest = rows[0][2]
    snapshot_items: list[OrderSnapshotItem] = []
    prep_times: list[int] = []
    total = 0

    for cart_item, dish, rest in rows:
        if rest.id != primary_rest.id:
            raise AppError(
                ErrorCode.RESTAURANT_CONFLICT,
                "Cart contains items from multiple restaurants.",
                status_code=409,
            )
        elig = check_dish_eligibility(fresh_user, rest, dish, check_city=True, check_open=True)
        elig.raise_if_invalid(status_code=400)

        line_total = int(dish.price) * int(cart_item.quantity)
        total += line_total
        prep_times.append(int(dish.prep_minutes))
        _, norm_allergens = normalize_dish_allergens(dish.allergens)
        snapshot_items.append(
            OrderSnapshotItem(
                dish_id=dish.id,
                name=dish.name,
                quantity=int(cart_item.quantity),
                unit_price=int(dish.price),
                line_total=line_total,
                veg_type=dish.veg_type,
                jain_friendly=bool(dish.jain_friendly),
                allergens=norm_allergens,
            )
        )

    cap = effective_budget(fresh_user, cart, inp.max_total)
    if total > cap:
        raise AppError(
            ErrorCode.BUDGET_EXCEEDED,
            f"Order total ₹{total} exceeds your budget cap of ₹{cap}.",
            status_code=400,
            details={"total": total, "cap": cap},
        )

    if inp.max_total is not None:
        update_active_max_total(cart, inp.max_total)

    eta = compute_eta_minutes(
        prep_times,
        fresh_user.lat,
        fresh_user.lng,
        primary_rest.lat,
        primary_rest.lng,
    )

    snapshot = OrderSnapshot(
        restaurant_id=primary_rest.id,
        restaurant_name=primary_rest.name,
        items=snapshot_items,
        total_amount=total,
        eta_minutes=eta,
        delivery_city=fresh_user.city,
        delivery_address=fresh_user.address,
        location_is_estimated=bool(fresh_user.location_is_estimated),
    )

    # Replace any previous pending confirmations for this cart.
    await invalidate_outstanding_confirmations(db, cart.id, now=current_time)

    raw_token = generate_confirmation_token()
    token_digest = hash_confirmation_token(raw_token)
    expires_at = current_time + timedelta(seconds=settings.confirmation_ttl_seconds)

    confirmation = Confirmation(
        token_digest=token_digest,
        user_id=fresh_user.id,
        cart_id=cart.id,
        cart_version=int(cart.version),
        profile_version=int(fresh_user.profile_version),
        restaurant_id=primary_rest.id,
        snapshot=snapshot.model_dump(mode="json"),
        total_amount=total,
        max_total_cap=cap,
        stage=1,
        parent_confirmation_id=None,
        expires_at=expires_at,
        created_at=current_time,
    )
    db.add(confirmation)
    await db.commit()

    requires_second = total > HIGH_VALUE_THRESHOLD_INR
    summary = (
        f"Preview ready for {primary_rest.name}: total ₹{total}, ETA ~{eta} min "
        f"(expires at {expires_at.isoformat()})."
    )
    if requires_second:
        summary += (
            f" Because ₹{total} exceeds ₹{HIGH_VALUE_THRESHOLD_INR}, "
            "two distinct confirmations are required."
        )

    return PreviewOrderOutput(
        ok=True,
        summary=summary,
        confirmation_id=raw_token,
        stage=1,
        expires_at=expires_at,
        snapshot=snapshot,
        total=total,
        eta_minutes=eta,
        cart_version=int(cart.version),
        requires_second_confirmation=requires_second,
    )


async def place_order(
    db: AsyncSession,
    user: User,
    inp: PlaceOrderInput,
    *,
    now: datetime | None = None,
) -> PlaceOrderOutput:
    """Redeem confirmation token atomically; enforce two-stage approval above ₹2,000."""
    settings = get_settings()
    current_time = ensure_utc(now or utc_now())

    digest = hash_confirmation_token(inp.confirmation_id)

    # Lock confirmation first (FOR UPDATE)
    conf_res = await db.execute(
        select(Confirmation)
        .where(Confirmation.token_digest == digest)
        .with_for_update()
    )
    confirmation = conf_res.scalar_one_or_none()

    # Keep other users' confirmations indistinguishable from missing/fabricated tokens.
    if confirmation is None or confirmation.user_id != user.id:
        raise AppError(
            ErrorCode.INVALID_CONFIRMATION,
            "Invalid or unrecognized confirmation ID. Please request a fresh preview.",
            status_code=400,
        )

    if confirmation.consumed_at is not None:
        raise AppError(
            ErrorCode.INVALID_CONFIRMATION,
            "This confirmation ID has already been used.",
            status_code=400,
            details={"reason": "already_consumed"},
        )

    if confirmation.invalidated_at is not None:
        raise AppError(
            ErrorCode.INVALID_CONFIRMATION,
            "This confirmation ID was invalidated by a subsequent change. Please preview again.",
            status_code=400,
            details={"reason": "invalidated"},
        )

    if ensure_utc(confirmation.expires_at) <= current_time:
        raise AppError(
            ErrorCode.INVALID_CONFIRMATION,
            "This confirmation ID has expired. Please request a fresh preview.",
            status_code=400,
            details={"reason": "expired"},
        )

    # Lock cart and reload fresh user inside the same transaction
    cart_res = await db.execute(
        select(Cart).where(Cart.id == confirmation.cart_id).with_for_update()
    )
    cart = cart_res.scalar_one_or_none()
    if cart is None or cart.user_id != user.id:
        raise AppError(
            ErrorCode.INVALID_CONFIRMATION,
            "Associated cart is unavailable. Please preview again.",
            status_code=400,
        )

    user_res = await db.execute(select(User).where(User.id == user.id))
    fresh_user = user_res.scalar_one()

    if int(cart.version) != int(confirmation.cart_version):
        raise AppError(
            ErrorCode.INVALID_CONFIRMATION,
            "Your cart changed after preview. Please request a fresh preview.",
            status_code=400,
            details={
                "reason": "cart_version_mismatch",
                "expected_version": int(confirmation.cart_version),
                "current_version": int(cart.version),
            },
        )

    if int(fresh_user.profile_version) != int(confirmation.profile_version):
        raise AppError(
            ErrorCode.INVALID_CONFIRMATION,
            "Your profile changed after preview. Please request a fresh preview.",
            status_code=400,
            details={
                "reason": "profile_version_mismatch",
                "expected_profile_version": int(confirmation.profile_version),
                "current_profile_version": int(fresh_user.profile_version),
            },
        )

    rows = await _load_locked_cart_rows(db, cart.id)
    if not rows:
        raise AppError(
            ErrorCode.INVALID_CONFIRMATION,
            "Your cart is empty. Please add items and preview again.",
            status_code=400,
        )

    primary_rest = rows[0][2]
    if primary_rest.id != confirmation.restaurant_id:
        raise AppError(
            ErrorCode.INVALID_CONFIRMATION,
            "Cart restaurant no longer matches the preview.",
            status_code=400,
        )

    # Revalidate open status, city, diet, and allergen eligibility against current DB state
    current_total = 0
    for cart_item, dish, rest in rows:
        if rest.id != confirmation.restaurant_id:
            raise AppError(
                ErrorCode.RESTAURANT_CONFLICT,
                "Cart contains items from multiple restaurants.",
                status_code=409,
            )
        elig = check_dish_eligibility(fresh_user, rest, dish, check_city=True, check_open=True)
        elig.raise_if_invalid(status_code=400)
        current_total += int(dish.price) * int(cart_item.quantity)

    # Detect any authoritative price change since preview
    if current_total != int(confirmation.total_amount):
        confirmation.invalidated_at = current_time
        await db.commit()
        raise AppError(
            ErrorCode.INVALID_CONFIRMATION,
            (
                f"Prices changed since preview (was ₹{confirmation.total_amount}, "
                f"now ₹{current_total}). Please request a fresh preview."
            ),
            status_code=400,
            details={
                "reason": "total_changed",
                "preview_total": int(confirmation.total_amount),
                "current_total": current_total,
            },
        )

    # Revalidate applicable cap
    cap = effective_budget(fresh_user, cart, confirmation.max_total_cap)
    if current_total > cap:
        raise AppError(
            ErrorCode.BUDGET_EXCEEDED,
            f"Order total ₹{current_total} exceeds your budget cap of ₹{cap}.",
            status_code=400,
            details={"total": current_total, "cap": cap},
        )

    snapshot = OrderSnapshot.model_validate(confirmation.snapshot)

    # Two-stage high-value approval gate (> ₹2,000; ₹2,000 places immediately, ₹2,001 requires stage 2)
    if current_total > HIGH_VALUE_THRESHOLD_INR and int(confirmation.stage) == 1:
        confirmation.consumed_at = current_time
        stage2_raw = generate_confirmation_token()
        stage2_digest = hash_confirmation_token(stage2_raw)
        stage2_expires = current_time + timedelta(seconds=settings.confirmation_ttl_seconds)

        stage2 = Confirmation(
            token_digest=stage2_digest,
            user_id=fresh_user.id,
            cart_id=cart.id,
            cart_version=int(cart.version),
            profile_version=int(fresh_user.profile_version),
            restaurant_id=confirmation.restaurant_id,
            snapshot=confirmation.snapshot,
            total_amount=current_total,
            max_total_cap=confirmation.max_total_cap,
            stage=2,
            parent_confirmation_id=confirmation.id,
            expires_at=stage2_expires,
            created_at=current_time,
        )
        db.add(stage2)
        await db.commit()

        return PlaceOrderOutput(
            ok=False,
            code=ErrorCode.SECOND_CONFIRMATION_REQUIRED.value,
            summary=(
                f"Second confirmation required: order total ₹{current_total} exceeds "
                f"₹{HIGH_VALUE_THRESHOLD_INR}. No order has been placed yet. "
                "Please confirm again using the new confirmation_id."
            ),
            total=current_total,
            eta_minutes=snapshot.eta_minutes,
            snapshot=snapshot,
            requires_second_confirmation=True,
            confirmation_id=stage2_raw,
            expires_at=stage2_expires,
        )

    # Final atomic placement: consume confirmation, insert order, clear cart
    confirmation.consumed_at = current_time
    order = Order(
        user_id=fresh_user.id,
        restaurant_id=confirmation.restaurant_id,
        final_confirmation_id=confirmation.id,
        snapshot=confirmation.snapshot,
        total_amount=current_total,
        placed_at=current_time,
        cancelled_at=None,
        created_at=current_time,
    )
    try:
        db.add(order)
        await db.flush()

        await db.execute(delete(CartItem).where(CartItem.cart_id == cart.id))
        cart.restaurant_id = None
        cart.version = int(cart.version) + 1
        cart.updated_at = current_time

        # Invalidate any other outstanding confirmations for this cart
        await invalidate_outstanding_confirmations(db, cart.id, now=current_time)

        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise AppError(
            ErrorCode.INVALID_CONFIRMATION,
            "This confirmation ID has already been redeemed.",
            status_code=400,
            details={"reason": "duplicate_redemption"},
        ) from exc

    return PlaceOrderOutput(
        ok=True,
        summary=(
            f"Order {order.id} placed with {snapshot.restaurant_name} "
            f"for ₹{current_total} (ETA ~{snapshot.eta_minutes} min, status PLACED)."
        ),
        order_id=str(order.id),
        status="PLACED",
        total=current_total,
        eta_minutes=snapshot.eta_minutes,
        placed_at=current_time,
        snapshot=snapshot,
        requires_second_confirmation=False,
    )
