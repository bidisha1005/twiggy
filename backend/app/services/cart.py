"""Versioned, locked, idempotent single-restaurant cart service."""

from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.auth import utc_now
from backend.app.core.errors import AppError, ErrorCode
from backend.app.models.cart import Cart, CartItem, MutationRequest
from backend.app.models.catalogue import Dish, Restaurant
from backend.app.models.confirmation import Confirmation
from backend.app.models.user import User
from backend.app.schemas.cart import (
    AddToCartInput,
    CartItemView,
    CartResponse,
    InvalidCartItem,
)
from backend.app.services.catalogue import find_eligible_alternatives
from backend.app.services.eta import compute_eta_minutes
from backend.app.services.policy import (
    check_dish_eligibility,
    effective_budget,
    format_allergen_note,
    normalize_dish_allergens,
    update_active_max_total,
)


def _payload_hash(inp: AddToCartInput) -> str:
    data = inp.model_dump(exclude={"request_id"}, mode="json")
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


async def invalidate_outstanding_confirmations(
    db: AsyncSession,
    cart_id: uuid.UUID,
    *,
    now: Any = None,
) -> int:
    """Invalidate every unconsumed, uninvalidated confirmation bound to a cart."""
    ts = now or utc_now()
    result = await db.execute(
        update(Confirmation)
        .where(
            Confirmation.cart_id == cart_id,
            Confirmation.consumed_at.is_(None),
            Confirmation.invalidated_at.is_(None),
        )
        .values(invalidated_at=ts)
    )
    return int(result.rowcount or 0)


async def get_or_create_cart(
    db: AsyncSession,
    user_id: uuid.UUID,
    *,
    for_update: bool = False,
) -> Cart:
    """Load the user's single cart, optionally acquiring a FOR UPDATE lock."""
    stmt = select(Cart).where(Cart.user_id == user_id)
    if for_update:
        stmt = stmt.with_for_update()
    result = await db.execute(stmt)
    cart = result.scalar_one_or_none()
    if cart is not None:
        return cart

    cart = Cart(user_id=user_id, version=1)
    db.add(cart)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        stmt = select(Cart).where(Cart.user_id == user_id)
        if for_update:
            stmt = stmt.with_for_update()
        result = await db.execute(stmt)
        cart = result.scalar_one()
    return cart


async def _load_cart_items_with_details(
    db: AsyncSession,
    cart_id: uuid.UUID,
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


async def _load_dish_with_restaurant(
    db: AsyncSession,
    dish_id: str,
) -> tuple[Dish, Restaurant]:
    stmt = (
        select(Dish, Restaurant)
        .join(Restaurant, Dish.restaurant_id == Restaurant.id)
        .where(Dish.id == dish_id)
    )
    result = await db.execute(stmt)
    row = result.first()
    if row is None:
        raise AppError(
            ErrorCode.NOT_FOUND,
            f"Dish '{dish_id}' was not found.",
            status_code=404,
        )
    return row[0], row[1]


async def build_cart_response(
    db: AsyncSession,
    user: User,
    cart: Cart,
) -> CartResponse:
    """Compute authoritative server-side CartResponse with live eligibility flags."""
    rows = await _load_cart_items_with_details(db, cart.id)
    cap = effective_budget(user, cart)

    if not rows:
        return CartResponse(
            ok=True,
            summary="Your cart is empty.",
            restaurant_id=None,
            restaurant_name=None,
            restaurant_is_open=None,
            items=[],
            total=0,
            item_count=0,
            budget=int(user.budget),
            active_max_total=cart.active_max_total,
            effective_cap=cap,
            remaining_budget=cap,
            eta_minutes=None,
            version=int(cart.version),
            invalid_items=[],
        )

    item_views: list[CartItemView] = []
    invalid_items: list[InvalidCartItem] = []
    prep_times: list[int] = []
    total = 0
    item_count = 0
    primary_rest = rows[0][2]

    for cart_item, dish, rest in rows:
        line_total = int(dish.price) * int(cart_item.quantity)
        total += line_total
        item_count += int(cart_item.quantity)
        prep_times.append(int(dish.prep_minutes))

        elig = check_dish_eligibility(user, rest, dish, check_city=True, check_open=True)
        known, norm_allergens = normalize_dish_allergens(dish.allergens)
        note = (
            format_allergen_note(norm_allergens)
            if known
            else "Allergen metadata unavailable — cannot confirm suitability"
        )

        item_views.append(
            CartItemView(
                dish_id=dish.id,
                name=dish.name,
                restaurant_id=rest.id,
                restaurant_name=rest.name,
                veg_type=dish.veg_type,  # type: ignore[arg-type]
                jain_friendly=bool(dish.jain_friendly),
                spice_level=int(dish.spice_level),
                allergens=norm_allergens,
                allergen_note=note,
                unit_price=int(dish.price),
                prep_minutes=int(dish.prep_minutes),
                quantity=int(cart_item.quantity),
                line_total=line_total,
                eligible=elig.ok,
                ineligible_code=elig.code.value if not elig.ok and elig.code else None,
                ineligible_reason=elig.message if not elig.ok else None,
            )
        )
        if not elig.ok and elig.code is not None:
            invalid_items.append(
                InvalidCartItem(
                    dish_id=dish.id,
                    name=dish.name,
                    code=elig.code.value,
                    message=elig.message,
                )
            )

    eta = compute_eta_minutes(
        prep_times,
        user.lat,
        user.lng,
        primary_rest.lat,
        primary_rest.lng,
    )
    remaining = cap - total

    summary = (
        f"Cart has {item_count} item(s) from {primary_rest.name} totaling ₹{total} "
        f"(ETA ~{eta} min, remaining budget ₹{remaining}, version {cart.version})."
    )
    if invalid_items:
        summary += f" {len(invalid_items)} item(s) require attention before checkout."
    elif total > cap:
        summary += f" Total exceeds your effective cap of ₹{cap}."

    return CartResponse(
        ok=True,
        summary=summary,
        restaurant_id=primary_rest.id,
        restaurant_name=primary_rest.name,
        restaurant_is_open=bool(primary_rest.is_open),
        items=item_views,
        total=total,
        item_count=item_count,
        budget=int(user.budget),
        active_max_total=cart.active_max_total,
        effective_cap=cap,
        remaining_budget=remaining,
        eta_minutes=eta,
        version=int(cart.version),
        invalid_items=invalid_items,
    )


async def view_cart(db: AsyncSession, user: User) -> CartResponse:
    """Read the user's cart with authoritative totals and eligibility checks."""
    cart = await get_or_create_cart(db, user.id, for_update=False)
    await db.commit()
    return await build_cart_response(db, user, cart)


async def recheck_cart_for_profile(
    db: AsyncSession,
    user: User,
) -> CartResponse:
    """Invalidate pending confirmations and recheck cart items after a profile change."""
    cart = await get_or_create_cart(db, user.id, for_update=True)
    await invalidate_outstanding_confirmations(db, cart.id)
    cart.updated_at = utc_now()
    await db.flush()
    response = await build_cart_response(db, user, cart)
    await db.commit()
    return response


def _check_expected_version(cart: Cart, expected_version: int | None) -> None:
    if expected_version is not None and int(cart.version) != int(expected_version):
        raise AppError(
            ErrorCode.STALE_CART,
            (
                f"Cart version mismatch: expected {expected_version}, "
                f"current version is {cart.version}. Please refresh your cart."
            ),
            status_code=409,
            details={"expected_version": expected_version, "current_version": int(cart.version)},
        )


def _check_total_within_cap(
    *,
    prospective_total: int,
    cap: int,
    alternatives: list[dict[str, Any]],
) -> None:
    if prospective_total > cap:
        raise AppError(
            ErrorCode.BUDGET_EXCEEDED,
            (
                f"Cart total ₹{prospective_total} would exceed your budget cap of ₹{cap}. "
                "Remove items, pick cheaper options, or explicitly update your budget."
            ),
            status_code=400,
            alternatives=alternatives,
            details={"prospective_total": prospective_total, "cap": cap},
        )


async def mutate_cart(
    db: AsyncSession,
    user: User,
    inp: AddToCartInput,
) -> CartResponse:
    """Execute add, set_quantity, remove, clear, or swap under FOR UPDATE lock."""
    # Acquire cart lock first so concurrent requests serialize cleanly.
    cart = await get_or_create_cart(db, user.id, for_update=True)

    # Idempotency check via mutation_requests
    op = "add_to_cart"
    p_hash: str | None = None
    if inp.request_id:
        p_hash = _payload_hash(inp)
        existing_req = await db.execute(
            select(MutationRequest).where(
                MutationRequest.user_id == user.id,
                MutationRequest.operation == op,
                MutationRequest.request_id == inp.request_id,
            )
        )
        prev = existing_req.scalar_one_or_none()
        if prev is not None:
            if prev.payload_hash != p_hash:
                raise AppError(
                    ErrorCode.CONFLICT,
                    "request_id was already used with different cart mutation parameters.",
                    status_code=409,
                )
            await db.commit()
            return CartResponse.model_validate(prev.response_json)

    _check_expected_version(cart, inp.expected_version)

    # Reload fresh user state inside transaction
    user_res = await db.execute(select(User).where(User.id == user.id))
    fresh_user = user_res.scalar_one()

    # Load current cart items + dishes + restaurants
    current_rows = await _load_cart_items_with_details(db, cart.id)
    current_by_dish = {ci.dish_id: (ci, dish, rest) for ci, dish, rest in current_rows}

    cap = effective_budget(fresh_user, cart, inp.max_total)

    if inp.action == "clear":
        # Preserve active_max_total so explicit caps are never silently reset.
        if inp.max_total is not None:
            update_active_max_total(cart, inp.max_total)
        await db.execute(delete(CartItem).where(CartItem.cart_id == cart.id))
        cart.restaurant_id = None
        cart.version = int(cart.version) + 1
        cart.updated_at = utc_now()
        await invalidate_outstanding_confirmations(db, cart.id)

    elif inp.action == "remove":
        assert inp.dish_id is not None
        if inp.dish_id not in current_by_dish:
            raise AppError(
                ErrorCode.NOT_FOUND,
                f"Dish '{inp.dish_id}' is not in your cart.",
                status_code=404,
            )
        target_ci, _, _ = current_by_dish[inp.dish_id]
        await db.delete(target_ci)
        await db.flush()
        remaining_count = len(current_by_dish) - 1
        if remaining_count == 0:
            cart.restaurant_id = None
        if inp.max_total is not None:
            update_active_max_total(cart, inp.max_total)
        cart.version = int(cart.version) + 1
        cart.updated_at = utc_now()
        await invalidate_outstanding_confirmations(db, cart.id)

    elif inp.action == "add":
        assert inp.dish_id is not None
        dish, rest = await _load_dish_with_restaurant(db, inp.dish_id)
        elig = check_dish_eligibility(fresh_user, rest, dish, check_city=True, check_open=True)
        if not elig.ok:
            alts = await find_eligible_alternatives(
                db, fresh_user, max_price=cap, restaurant_id=rest.id if rest.is_open else None
            )
            if not alts:
                alts = await find_eligible_alternatives(db, fresh_user, max_price=cap)
            elig.raise_if_invalid(status_code=400, alternatives=alts)

        switching_restaurant = bool(
            current_rows and cart.restaurant_id is not None and cart.restaurant_id != rest.id
        )
        if switching_restaurant and not inp.replace_cart:
            raise AppError(
                ErrorCode.RESTAURANT_CONFLICT,
                (
                    f"Your cart already has items from {current_rows[0][2].name}. "
                    f"Ask before clearing it to add from {rest.name}."
                ),
                status_code=409,
                details={
                    "current_restaurant_id": cart.restaurant_id,
                    "current_restaurant_name": current_rows[0][2].name,
                    "requested_restaurant_id": rest.id,
                    "requested_restaurant_name": rest.name,
                },
            )

        if switching_restaurant and inp.replace_cart:
            prospective_total = int(dish.price) * int(inp.quantity)
        else:
            existing_total = sum(int(d.price) * int(ci.quantity) for ci, d, _ in current_rows)
            prospective_total = existing_total + (int(dish.price) * int(inp.quantity))

        if prospective_total > cap:
            alts = await find_eligible_alternatives(
                db, fresh_user, max_price=cap, restaurant_id=rest.id
            )
            if not alts:
                alts = await find_eligible_alternatives(db, fresh_user, max_price=cap)
            _check_total_within_cap(
                prospective_total=prospective_total,
                cap=cap,
                alternatives=alts,
            )

        # Persist stricter cap only once validation passes
        if inp.max_total is not None:
            update_active_max_total(cart, inp.max_total)

        if switching_restaurant and inp.replace_cart:
            await db.execute(delete(CartItem).where(CartItem.cart_id == cart.id))
            await db.flush()
            cart.restaurant_id = rest.id
            db.add(CartItem(cart_id=cart.id, dish_id=dish.id, quantity=int(inp.quantity)))
        elif dish.id in current_by_dish:
            existing_ci = current_by_dish[dish.id][0]
            existing_ci.quantity = int(existing_ci.quantity) + int(inp.quantity)
        else:
            cart.restaurant_id = rest.id
            db.add(CartItem(cart_id=cart.id, dish_id=dish.id, quantity=int(inp.quantity)))

        cart.version = int(cart.version) + 1
        cart.updated_at = utc_now()
        await invalidate_outstanding_confirmations(db, cart.id)

    elif inp.action == "set_quantity":
        assert inp.dish_id is not None
        if inp.dish_id not in current_by_dish:
            raise AppError(
                ErrorCode.NOT_FOUND,
                f"Dish '{inp.dish_id}' is not in your cart.",
                status_code=404,
            )
        target_ci, dish, rest = current_by_dish[inp.dish_id]
        elig = check_dish_eligibility(fresh_user, rest, dish, check_city=True, check_open=True)
        if not elig.ok:
            alts = await find_eligible_alternatives(db, fresh_user, max_price=cap)
            elig.raise_if_invalid(status_code=400, alternatives=alts)

        other_total = sum(
            int(d.price) * int(ci.quantity)
            for ci, d, _ in current_rows
            if ci.dish_id != dish.id
        )
        prospective_total = other_total + (int(dish.price) * int(inp.quantity))
        if prospective_total > cap:
            remaining = max(0, cap - other_total)
            alts = await find_eligible_alternatives(
                db, fresh_user, max_price=remaining if remaining > 0 else cap, restaurant_id=rest.id
            )
            _check_total_within_cap(
                prospective_total=prospective_total,
                cap=cap,
                alternatives=alts,
            )

        if inp.max_total is not None:
            update_active_max_total(cart, inp.max_total)

        target_ci.quantity = int(inp.quantity)
        cart.version = int(cart.version) + 1
        cart.updated_at = utc_now()
        await invalidate_outstanding_confirmations(db, cart.id)

    elif inp.action == "swap":
        assert inp.dish_id is not None
        assert inp.replacement_dish_id is not None
        if inp.dish_id not in current_by_dish:
            raise AppError(
                ErrorCode.NOT_FOUND,
                f"Original dish '{inp.dish_id}' is not in your cart.",
                status_code=404,
            )
        orig_ci, orig_dish, orig_rest = current_by_dish[inp.dish_id]
        rep_dish, rep_rest = await _load_dish_with_restaurant(db, inp.replacement_dish_id)

        # 1. Validate replacement dish eligibility BEFORE removing original
        elig = check_dish_eligibility(
            fresh_user, rep_rest, rep_dish, check_city=True, check_open=True
        )
        if not elig.ok:
            alts = await find_eligible_alternatives(
                db, fresh_user, max_price=cap, restaurant_id=orig_rest.id
            )
            if not alts:
                alts = await find_eligible_alternatives(db, fresh_user, max_price=cap)
            elig.raise_if_invalid(status_code=400, alternatives=alts)

        # 2. Enforce single-restaurant constraint if other items remain
        other_rows = [row for row in current_rows if row[0].dish_id != orig_dish.id]
        if other_rows and rep_rest.id != orig_rest.id:
            raise AppError(
                ErrorCode.RESTAURANT_CONFLICT,
                (
                    f"Cannot swap to {rep_dish.name} from {rep_rest.name} while other items "
                    f"from {orig_rest.name} remain in your cart."
                ),
                status_code=409,
                details={
                    "current_restaurant_id": orig_rest.id,
                    "requested_restaurant_id": rep_rest.id,
                },
            )

        # 3. Validate whole-cart total cap BEFORE removing original
        # (other_total already includes any existing quantity of rep_dish_id.)
        other_total = sum(int(d.price) * int(ci.quantity) for ci, d, _ in other_rows)
        prospective_total = other_total + (int(rep_dish.price) * int(inp.quantity))

        if prospective_total > cap:
            remaining = max(0, cap - other_total)
            alts = await find_eligible_alternatives(
                db, fresh_user, max_price=remaining if remaining > 0 else cap, restaurant_id=orig_rest.id
            )
            _check_total_within_cap(
                prospective_total=prospective_total,
                cap=cap,
                alternatives=alts,
            )

        # 4. All checks passed -> apply atomic swap
        if inp.max_total is not None:
            update_active_max_total(cart, inp.max_total)

        if rep_dish.id == orig_dish.id:
            orig_ci.quantity = int(inp.quantity)
        elif rep_dish.id in current_by_dish:
            existing_rep_ci = current_by_dish[rep_dish.id][0]
            existing_rep_ci.quantity = int(existing_rep_ci.quantity) + int(inp.quantity)
            await db.delete(orig_ci)
        else:
            await db.delete(orig_ci)
            await db.flush()
            cart.restaurant_id = rep_rest.id
            db.add(CartItem(cart_id=cart.id, dish_id=rep_dish.id, quantity=int(inp.quantity)))

        cart.version = int(cart.version) + 1
        cart.updated_at = utc_now()
        await invalidate_outstanding_confirmations(db, cart.id)

    else:
        raise AppError(
            ErrorCode.VALIDATION_ERROR,
            f"Unsupported cart action '{inp.action}'.",
            status_code=400,
        )

    await db.flush()
    response = await build_cart_response(db, fresh_user, cart)

    if inp.request_id and p_hash is not None:
        db.add(
            MutationRequest(
                user_id=user.id,
                operation=op,
                request_id=inp.request_id,
                payload_hash=p_hash,
                response_json=response.model_dump(mode="json"),
            )
        )

    await db.commit()
    return response
