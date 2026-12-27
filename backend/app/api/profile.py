"""Profile read and update routes with confirmation invalidation & cart recheck."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api.auth import user_to_profile
from backend.app.core.auth import get_current_user, utc_now
from backend.app.core.config import CITY_CENTROIDS, CITY_DEFAULT_ADDRESS
from backend.app.core.db import get_db
from backend.app.models.cart import Cart
from backend.app.models.catalogue import Dish, Restaurant
from backend.app.models.confirmation import Confirmation
from backend.app.models.user import User
from backend.app.schemas.profile import AuthSessionResponse, ProfileResponse, ProfileUpdateRequest

router = APIRouter(prefix="/api", tags=["profile"])


async def _check_cart_after_profile_change(
    db: AsyncSession,
    user: User,
) -> list[dict[str, Any]]:
    result = await db.execute(select(Cart).where(Cart.user_id == user.id))
    cart = result.scalar_one_or_none()
    if cart is None or not cart.items:
        return []

    dish_ids = [item.dish_id for item in cart.items]
    dishes_rows = (
        await db.execute(
            select(Dish, Restaurant)
            .join(Restaurant, Dish.restaurant_id == Restaurant.id)
            .where(Dish.id.in_(dish_ids))
        )
    ).all()
    dish_map = {dish.id: (dish, rest) for dish, rest in dishes_rows}

    try:
        from backend.app.services.policy import check_dish_eligibility
    except ImportError:
        check_dish_eligibility = None  # type: ignore[assignment]

    invalid: list[dict[str, Any]] = []
    for item in cart.items:
        pair = dish_map.get(item.dish_id)
        if pair is None:
            invalid.append(
                {
                    "dish_id": item.dish_id,
                    "name": item.dish_id,
                    "code": "NOT_FOUND",
                    "message": "Dish is no longer available.",
                }
            )
            continue
        dish, rest = pair
        if check_dish_eligibility is not None:
            check = check_dish_eligibility(user, rest, dish)
            if check is not None and not getattr(check, "ok", True):
                raw_code = getattr(check, "code", "INELIGIBLE")
                code_str = raw_code.value if hasattr(raw_code, "value") else str(raw_code)
                invalid.append(
                    {
                        "dish_id": dish.id,
                        "name": dish.name,
                        "code": code_str,
                        "message": getattr(check, "message", "Item is incompatible with updated profile."),
                    }
                )
        else:
            # Minimal fallback before services/policy.py is wired.
            if rest.city != user.city:
                invalid.append(
                    {
                        "dish_id": dish.id,
                        "name": dish.name,
                        "code": "CITY_MISMATCH",
                        "message": f"Dish is in {rest.city}, not {user.city}.",
                    }
                )
            elif not rest.is_open:
                invalid.append(
                    {
                        "dish_id": dish.id,
                        "name": dish.name,
                        "code": "CLOSED",
                        "message": f"{rest.name} is currently closed.",
                    }
                )
            elif user.diet == "veg" and dish.veg_type != "veg":
                invalid.append(
                    {
                        "dish_id": dish.id,
                        "name": dish.name,
                        "code": "DIET_CONFLICT",
                        "message": f"{dish.name} does not match veg diet.",
                    }
                )
            elif user.diet == "jain" and (dish.veg_type != "veg" or not dish.jain_friendly):
                invalid.append(
                    {
                        "dish_id": dish.id,
                        "name": dish.name,
                        "code": "DIET_CONFLICT",
                        "message": f"{dish.name} is not Jain-friendly.",
                    }
                )
            elif user.diet == "eggetarian" and dish.veg_type not in {"veg", "egg"}:
                invalid.append(
                    {
                        "dish_id": dish.id,
                        "name": dish.name,
                        "code": "DIET_CONFLICT",
                        "message": f"{dish.name} does not match eggetarian diet.",
                    }
                )
            else:
                conflicts = sorted(set(user.allergens or []) & set(dish.allergens or []))
                if conflicts:
                    invalid.append(
                        {
                            "dish_id": dish.id,
                            "name": dish.name,
                            "code": "ALLERGEN_CONFLICT",
                            "message": f"{dish.name} lists allergen(s): {', '.join(conflicts)}.",
                        }
                    )
    return invalid


@router.get("/profile", response_model=ProfileResponse, status_code=200)
async def get_profile(user: User = Depends(get_current_user)) -> ProfileResponse:
    return user_to_profile(user)


@router.patch("/profile", response_model=AuthSessionResponse, status_code=200)
async def update_profile(
    payload: ProfileUpdateRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> AuthSessionResponse:
    changed = False

    if payload.name is not None and payload.name != user.name:
        user.name = payload.name
        changed = True
    if payload.city is not None and payload.city != user.city:
        user.city = payload.city
        if payload.lat is None or payload.lng is None:
            lat, lng = CITY_CENTROIDS[payload.city]
            user.lat = lat
            user.lng = lng
            user.location_is_estimated = True
            if payload.address is None:
                user.address = CITY_DEFAULT_ADDRESS[payload.city]
        changed = True
    if payload.lat is not None and payload.lng is not None:
        user.lat = float(payload.lat)
        user.lng = float(payload.lng)
        user.location_is_estimated = False
        changed = True
    if payload.address is not None:
        user.address = payload.address.strip()
        changed = True
    if payload.diet is not None and payload.diet != user.diet:
        user.diet = payload.diet
        changed = True
    if payload.allergens is not None and payload.allergens != list(user.allergens or []):
        user.allergens = payload.allergens
        changed = True
    if payload.budget is not None and payload.budget != user.budget:
        user.budget = payload.budget
        changed = True
        # An explicit profile budget revision supersedes any older turn-level cart cap.
        cart_row = (
            await db.execute(select(Cart).where(Cart.user_id == user.id))
        ).scalar_one_or_none()
        if cart_row is not None and cart_row.active_max_total is not None:
            cart_row.active_max_total = None

    if changed:
        user.profile_version += 1
        user.updated_at = utc_now()
        # Invalidate all outstanding unconsumed checkout confirmations for this user.
        await db.execute(
            update(Confirmation)
            .where(
                Confirmation.user_id == user.id,
                Confirmation.consumed_at.is_(None),
                Confirmation.invalidated_at.is_(None),
            )
            .values(invalidated_at=utc_now())
        )
        await db.commit()
        await db.refresh(user)

    invalid_items = await _check_cart_after_profile_change(db, user)
    return AuthSessionResponse(user=user_to_profile(user), invalid_cart_items=invalid_items)
