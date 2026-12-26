"""Catalogue search and menu retrieval enforcing single-dish simultaneous filters."""

from __future__ import annotations

import base64
import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.errors import AppError, ErrorCode
from backend.app.models.catalogue import Dish, Restaurant
from backend.app.models.user import User
from backend.app.schemas.catalogue import (
    DishSummary,
    GetMenuInput,
    GetMenuOutput,
    RestaurantMatch,
    SearchRestaurantsInput,
    SearchRestaurantsOutput,
)
from backend.app.services.eta import compute_eta_minutes, haversine_km
from backend.app.services.policy import (
    build_dish_summary,
    check_dish_eligibility,
    safe_normalize_exclusions,
    sanitize_restaurant_for_model,
)


def _encode_cursor(offset: int) -> str:
    raw = json.dumps({"offset": offset}, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")


def _decode_cursor(cursor: str | None) -> int:
    if not cursor:
        return 0
    try:
        decoded = base64.urlsafe_b64decode(cursor.encode("ascii")).decode("utf-8")
        data = json.loads(decoded)
        offset = int(data["offset"])
    except Exception as exc:
        raise AppError(
            ErrorCode.VALIDATION_ERROR,
            "Invalid pagination cursor.",
            status_code=400,
        ) from exc
    if offset < 0:
        raise AppError(
            ErrorCode.VALIDATION_ERROR,
            "Invalid pagination cursor offset.",
            status_code=400,
        )
    return offset


def _validate_filter_ranges(
    min_spice: int | None,
    max_spice: int | None,
) -> None:
    if min_spice is not None and max_spice is not None and min_spice > max_spice:
        raise AppError(
            ErrorCode.VALIDATION_ERROR,
            "min_spice cannot be greater than max_spice.",
            status_code=400,
        )


def _dish_matches_filters(
    *,
    user: User,
    restaurant: Restaurant,
    dish: Dish,
    eta_minutes: int,
    query_lower: str | None,
    cuisine_lower: str | None,
    veg: bool | None,
    min_rating: float | None,
    max_price: int | None,
    max_eta_minutes: int | None,
    min_spice: int | None,
    max_spice: int | None,
    extra_excluded_allergens: list[str],
    check_open: bool,
    filter_rating_on_dish: bool,
) -> bool:
    if cuisine_lower is not None and restaurant.cuisine.lower() != cuisine_lower:
        return False

    elig = check_dish_eligibility(
        user,
        restaurant,
        dish,
        extra_excluded_allergens=extra_excluded_allergens,
        require_veg_only=bool(veg is True),
        check_city=True,
        check_open=check_open,
    )
    if not elig.ok:
        return False

    if query_lower is not None:
        in_dish = query_lower in dish.name.lower()
        in_rest = query_lower in restaurant.name.lower()
        in_cuisine = query_lower in restaurant.cuisine.lower()
        if not (in_dish or in_rest or in_cuisine):
            return False

    if min_rating is not None:
        target_rating = float(dish.rating) if filter_rating_on_dish else float(restaurant.rating)
        if target_rating < float(min_rating):
            return False

    if max_price is not None and int(dish.price) > int(max_price):
        return False

    if max_eta_minutes is not None and int(eta_minutes) > int(max_eta_minutes):
        return False

    if min_spice is not None and int(dish.spice_level) < int(min_spice):
        return False

    if max_spice is not None and int(dish.spice_level) > int(max_spice):
        return False

    return True


async def search_restaurants(
    db: AsyncSession,
    user: User,
    inp: SearchRestaurantsInput,
) -> SearchRestaurantsOutput:
    """Search open restaurants in user's city where a single eligible dish meets all filters."""
    _validate_filter_ranges(inp.min_spice, inp.max_spice)
    extra_excluded = safe_normalize_exclusions(None, inp.excluded_allergens)
    combined_excluded = safe_normalize_exclusions(user.allergens, extra_excluded)
    offset = _decode_cursor(inp.cursor)

    query_lower = inp.query.strip().lower() if inp.query and inp.query.strip() else None
    cuisine_lower = inp.cuisine.strip().lower() if inp.cuisine and inp.cuisine.strip() else None

    rest_stmt = select(Restaurant).where(
        Restaurant.city == user.city,
        Restaurant.is_open.is_(True),
    )
    rest_result = await db.execute(rest_stmt)
    restaurants = [
        r
        for r in rest_result.scalars().all()
        if cuisine_lower is None or r.cuisine.lower() == cuisine_lower
    ]

    if not restaurants:
        return SearchRestaurantsOutput(
            ok=True,
            summary=f"No open restaurants matched your filters in {user.city}.",
            results=[],
            total_matches=0,
            next_cursor=None,
            applied_filters=_applied_filters(user, inp, combined_excluded),
        )

    rest_by_id = {r.id: r for r in restaurants}
    dish_stmt = select(Dish).where(Dish.restaurant_id.in_(list(rest_by_id.keys())))
    dish_result = await db.execute(dish_stmt)
    dishes_by_rest: dict[str, list[Dish]] = {r.id: [] for r in restaurants}
    for dish in dish_result.scalars().all():
        dishes_by_rest[dish.restaurant_id].append(dish)

    matches: list[RestaurantMatch] = []
    for rest in restaurants:
        dist_km = round(
            haversine_km(user.lat, user.lng, rest.lat, rest.lng),
            3,
        )
        matching_pairs: list[tuple[Dish, int]] = []
        for dish in dishes_by_rest.get(rest.id, []):
            eta = compute_eta_minutes(
                [dish.prep_minutes],
                user.lat,
                user.lng,
                rest.lat,
                rest.lng,
            )
            if _dish_matches_filters(
                user=user,
                restaurant=rest,
                dish=dish,
                eta_minutes=eta,
                query_lower=query_lower,
                cuisine_lower=cuisine_lower,
                veg=inp.veg,
                min_rating=inp.min_rating,
                max_price=inp.max_price,
                max_eta_minutes=inp.max_eta_minutes,
                min_spice=inp.min_spice,
                max_spice=inp.max_spice,
                extra_excluded_allergens=extra_excluded,
                check_open=True,
                filter_rating_on_dish=False,
            ):
                matching_pairs.append((dish, eta))

        if not matching_pairs:
            continue

        # Best single matching dish: lowest ETA, lowest price, highest dish rating, stable ID
        matching_pairs.sort(
            key=lambda pair: (pair[1], pair[0].price, -float(pair[0].rating), pair[0].id)
        )
        best_dish, best_eta = matching_pairs[0]
        matches.append(
            RestaurantMatch(
                restaurant=sanitize_restaurant_for_model(rest),
                matching_dish=build_dish_summary(best_dish, rest, eta_minutes=best_eta),
                eta_minutes=best_eta,
                distance_km=dist_km,
                matching_dish_count=len(matching_pairs),
            )
        )

    # Ranking: rating DESC, eta ASC, price ASC, id ASC
    matches.sort(
        key=lambda m: (
            -float(m.restaurant.rating),
            m.eta_minutes,
            m.matching_dish.price,
            m.restaurant.id,
        )
    )

    total = len(matches)
    page = matches[offset : offset + inp.limit]
    next_cursor = _encode_cursor(offset + inp.limit) if offset + inp.limit < total else None

    if page:
        summary = (
            f"Found {total} open restaurant(s) in {user.city} matching your filters "
            f"(showing {len(page)})."
        )
    else:
        summary = f"No open restaurants matched all filters in {user.city}."

    return SearchRestaurantsOutput(
        ok=True,
        summary=summary,
        results=page,
        total_matches=total,
        next_cursor=next_cursor,
        applied_filters=_applied_filters(user, inp, combined_excluded),
    )


def _applied_filters(
    user: User,
    inp: SearchRestaurantsInput,
    combined_excluded: list[str],
) -> dict[str, Any]:
    return {
        "city": user.city,
        "diet": user.diet,
        "excluded_allergens": combined_excluded,
        "query": inp.query,
        "cuisine": inp.cuisine,
        "veg": inp.veg,
        "min_rating": inp.min_rating,
        "max_price": inp.max_price,
        "max_eta_minutes": inp.max_eta_minutes,
        "min_spice": inp.min_spice,
        "max_spice": inp.max_spice,
    }


async def get_menu(
    db: AsyncSession,
    user: User,
    inp: GetMenuInput,
) -> GetMenuOutput:
    """Return a restaurant summary and its eligible dishes respecting is_open and filters."""
    _validate_filter_ranges(inp.min_spice, inp.max_spice)
    extra_excluded = safe_normalize_exclusions(None, inp.excluded_allergens)
    offset = _decode_cursor(inp.cursor)

    rest_result = await db.execute(
        select(Restaurant).where(Restaurant.id == inp.restaurant_id)
    )
    restaurant = rest_result.scalar_one_or_none()
    if restaurant is None:
        raise AppError(
            ErrorCode.NOT_FOUND,
            f"Restaurant '{inp.restaurant_id}' was not found.",
            status_code=404,
        )

    if restaurant.city != user.city:
        raise AppError(
            ErrorCode.CITY_MISMATCH,
            (
                f"{restaurant.name} is in {restaurant.city}, outside your "
                f"selected city ({user.city})."
            ),
            status_code=400,
            details={"restaurant_city": restaurant.city, "user_city": user.city},
        )

    safe_rest = sanitize_restaurant_for_model(restaurant)

    if not restaurant.is_open:
        return GetMenuOutput(
            ok=True,
            summary=(
                f"{restaurant.name} ({restaurant.id}) is currently closed "
                f"(listed hours: {restaurant.open_hours}). Ordering is unavailable."
            ),
            restaurant=safe_rest,
            dishes=[],
            eta_range_minutes=None,
            next_cursor=None,
        )

    query_lower = inp.query.strip().lower() if inp.query and inp.query.strip() else None

    dish_result = await db.execute(
        select(Dish).where(Dish.restaurant_id == restaurant.id)
    )
    eligible_items: list[DishSummary] = []
    for dish in dish_result.scalars().all():
        eta = compute_eta_minutes(
            [dish.prep_minutes],
            user.lat,
            user.lng,
            restaurant.lat,
            restaurant.lng,
        )
        if _dish_matches_filters(
            user=user,
            restaurant=restaurant,
            dish=dish,
            eta_minutes=eta,
            query_lower=query_lower,
            cuisine_lower=None,
            veg=inp.veg,
            min_rating=inp.min_rating,
            max_price=inp.max_price,
            max_eta_minutes=inp.max_eta_minutes,
            min_spice=inp.min_spice,
            max_spice=inp.max_spice,
            extra_excluded_allergens=extra_excluded,
            check_open=True,
            filter_rating_on_dish=True,
        ):
            eligible_items.append(build_dish_summary(dish, restaurant, eta_minutes=eta))

    eligible_items.sort(
        key=lambda d: (-float(d.rating), d.eta_minutes or 0, d.price, d.id)
    )

    eta_range: list[int] | None = None
    if eligible_items:
        etas = [d.eta_minutes for d in eligible_items if d.eta_minutes is not None]
        if etas:
            eta_range = [min(etas), max(etas)]

    total = len(eligible_items)
    page = eligible_items[offset : offset + inp.limit]
    next_cursor = _encode_cursor(offset + inp.limit) if offset + inp.limit < total else None

    summary = (
        f"{restaurant.name} ({restaurant.id}) has {total} eligible dish(es) matching your preferences."
        if total
        else f"{restaurant.name} ({restaurant.id}) has no dishes matching your current preferences."
    )

    return GetMenuOutput(
        ok=True,
        summary=summary,
        restaurant=safe_rest,
        dishes=page,
        eta_range_minutes=eta_range,
        next_cursor=next_cursor,
    )


async def find_eligible_alternatives(
    db: AsyncSession,
    user: User,
    *,
    max_price: int | None = None,
    max_spice: int | None = None,
    restaurant_id: str | None = None,
    limit: int = 3,
) -> list[dict[str, Any]]:
    """Find a few real permissible alternatives to accompany a policy rejection."""
    rest_stmt = select(Restaurant).where(
        Restaurant.city == user.city,
        Restaurant.is_open.is_(True),
    )
    if restaurant_id is not None:
        rest_stmt = rest_stmt.where(Restaurant.id == restaurant_id)
    rest_result = await db.execute(rest_stmt)
    restaurants = rest_result.scalars().all()
    if not restaurants:
        return []

    rest_by_id = {r.id: r for r in restaurants}
    dish_result = await db.execute(
        select(Dish).where(Dish.restaurant_id.in_(list(rest_by_id.keys())))
    )
    candidates: list[tuple[int, float, str, dict[str, Any]]] = []
    for dish in dish_result.scalars().all():
        rest = rest_by_id[dish.restaurant_id]
        elig = check_dish_eligibility(user, rest, dish, check_city=True, check_open=True)
        if not elig.ok:
            continue
        if max_price is not None and int(dish.price) > int(max_price):
            continue
        if max_spice is not None and int(dish.spice_level) > int(max_spice):
            continue
        eta = compute_eta_minutes(
            [dish.prep_minutes], user.lat, user.lng, rest.lat, rest.lng
        )
        candidates.append(
            (
                int(dish.price),
                -float(dish.rating),
                dish.id,
                {
                    "dish_id": dish.id,
                    "name": dish.name,
                    "restaurant_id": rest.id,
                    "restaurant_name": rest.name,
                    "price": int(dish.price),
                    "spice_level": int(dish.spice_level),
                    "rating": float(dish.rating),
                    "eta_minutes": eta,
                },
            )
        )

    candidates.sort(key=lambda item: (item[0], item[1], item[2]))
    return [item[3] for item in candidates[:limit]]
