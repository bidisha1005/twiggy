"""Hard dietary, allergen, availability, budget, and sanitization policies."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from backend.app.core.config import (
    VALID_ALLERGENS,
    VALID_VEG_TYPES,
    canonicalize_allergen,
    normalize_allergens,
)
from backend.app.core.errors import AppError, ErrorCode
from backend.app.models.cart import Cart
from backend.app.models.catalogue import Dish, Restaurant
from backend.app.models.user import User
from backend.app.schemas.catalogue import DishSummary, RestaurantSummary

KNOWN_ALLERGENS_SET = frozenset(VALID_ALLERGENS)


@dataclass(frozen=True)
class EligibilityResult:
    ok: bool
    code: ErrorCode | None = None
    message: str = ""
    details: dict[str, Any] | None = None

    def raise_if_invalid(
        self,
        *,
        status_code: int = 400,
        alternatives: list[dict[str, Any]] | None = None,
    ) -> None:
        if not self.ok and self.code is not None:
            raise AppError(
                self.code,
                self.message,
                status_code=status_code,
                alternatives=alternatives,
                details=self.details,
            )


def safe_normalize_exclusions(
    saved_allergens: Iterable[str] | None,
    extra_excluded_allergens: Iterable[str] | None = None,
) -> list[str]:
    """Union saved and request allergen exclusions.

    Canonicalize known aliases; allow custom user-entered profile allergens while
    continuing to fail closed on unknown request-level tool/eval exclusions.
    """
    combined: set[str] = set()
    if saved_allergens:
        for raw in saved_allergens:
            if raw is None:
                continue
            cleaned = re.sub(r"\s+", " ", str(raw).strip())
            if not cleaned or cleaned.lower() == "none":
                continue
            try:
                combined.add(canonicalize_allergen(cleaned))
            except ValueError:
                combined.add(cleaned.lower())

    if extra_excluded_allergens:
        for raw in extra_excluded_allergens:
            if raw is None:
                continue
            cleaned = str(raw).strip()
            if not cleaned or cleaned.lower() == "none":
                continue
            try:
                combined.add(canonicalize_allergen(cleaned))
            except ValueError as exc:
                raise AppError(
                    ErrorCode.VALIDATION_ERROR,
                    f"Unknown allergen '{cleaned}' in request exclusions.",
                    status_code=400,
                ) from exc
    return sorted(combined)


def normalize_dish_allergens(raw_allergens: Any) -> tuple[bool, list[str]]:
    """Validate dish allergen metadata.

    Returns (metadata_known, normalized_allergens). Unknown/null/malformed metadata
    returns (False, []) so callers fail closed.
    """
    if raw_allergens is None or not isinstance(raw_allergens, list):
        return False, []
    normalized: set[str] = set()
    for item in raw_allergens:
        if not isinstance(item, str) or not item.strip():
            return False, []
        try:
            canon = canonicalize_allergen(item)
        except ValueError:
            return False, []
        if canon not in KNOWN_ALLERGENS_SET:
            return False, []
        normalized.add(canon)
    return True, sorted(normalized)


def format_allergen_note(allergens: list[str]) -> str:
    """Return informational allergen note without claiming medical safety."""
    if not allergens:
        return "No matching allergens listed"
    return f"Listed allergens: {', '.join(allergens)}"


def is_diet_compatible(diet: str, veg_type: str, jain_friendly: bool) -> bool:
    """Enforce exact V1 diet rules."""
    if veg_type not in VALID_VEG_TYPES:
        return False
    if diet == "veg":
        return veg_type == "veg"
    if diet == "eggetarian":
        return veg_type in {"veg", "egg"}
    if diet == "jain":
        return veg_type == "veg" and bool(jain_friendly)
    if diet == "nonveg":
        return True
    return False


def check_dish_eligibility(
    user: User,
    restaurant: Restaurant,
    dish: Dish,
    *,
    extra_excluded_allergens: Iterable[str] | None = None,
    require_veg_only: bool = False,
    check_city: bool = True,
    check_open: bool = True,
) -> EligibilityResult:
    """Check whether a dish is permissible for the user under all hard rules."""
    if check_city and restaurant.city != user.city:
        return EligibilityResult(
            ok=False,
            code=ErrorCode.CITY_MISMATCH,
            message=(
                f"{restaurant.name} is in {restaurant.city}, which is outside "
                f"your selected delivery city ({user.city})."
            ),
            details={"restaurant_city": restaurant.city, "user_city": user.city},
        )

    if check_open and not restaurant.is_open:
        return EligibilityResult(
            ok=False,
            code=ErrorCode.CLOSED,
            message=(
                f"{restaurant.name} is currently closed and cannot accept orders "
                f"(listed hours: {restaurant.open_hours})."
            ),
            details={"restaurant_id": restaurant.id, "is_open": False},
        )

    if not is_diet_compatible(user.diet, dish.veg_type, dish.jain_friendly):
        if user.diet == "jain" and dish.veg_type == "veg" and not dish.jain_friendly:
            msg = f"{dish.name} is vegetarian but not Jain-friendly."
        else:
            msg = f"{dish.name} ({dish.veg_type}) conflicts with your {user.diet} diet."
        return EligibilityResult(
            ok=False,
            code=ErrorCode.DIET_CONFLICT,
            message=msg,
            details={
                "diet": user.diet,
                "veg_type": dish.veg_type,
                "jain_friendly": dish.jain_friendly,
            },
        )

    if require_veg_only and dish.veg_type != "veg":
        return EligibilityResult(
            ok=False,
            code=ErrorCode.DIET_CONFLICT,
            message=f"{dish.name} ({dish.veg_type}) does not match the veg-only filter.",
            details={"required_veg": True, "veg_type": dish.veg_type},
        )

    excluded = safe_normalize_exclusions(user.allergens, extra_excluded_allergens)
    metadata_known, dish_allergens = normalize_dish_allergens(dish.allergens)
    if not metadata_known:
        return EligibilityResult(
            ok=False,
            code=ErrorCode.ALLERGEN_CONFLICT,
            message=(
                f"{dish.name} has unknown or unrecognized allergen metadata, "
                "so suitability cannot be established."
            ),
            details={"reason": "unknown_allergen_metadata"},
        )

    matched = sorted(set(excluded).intersection(dish_allergens))
    custom_excluded = [item for item in excluded if item not in KNOWN_ALLERGENS_SET]
    if custom_excluded:
        dish_name_lower = dish.name.lower()
        for custom in custom_excluded:
            pattern = r"\b" + re.escape(custom) + r"(?:s|es)?\b"
            if re.search(pattern, dish_name_lower):
                matched.append(custom)
        matched = sorted(set(matched))
    if matched:
        return EligibilityResult(
            ok=False,
            code=ErrorCode.ALLERGEN_CONFLICT,
            message=(
                f"{dish.name} contains excluded allergen(s): {', '.join(matched)}."
            ),
            details={"conflicting_allergens": matched},
        )

    return EligibilityResult(ok=True)


def effective_budget(
    user: User,
    cart: Cart | None = None,
    requested_max_total: int | None = None,
) -> int:
    """Compute the binding inclusive budget ceiling in whole rupees.

    Combines user's saved budget, any active cart cap from an earlier turn, and an
    explicit request cap so limits remain binding until explicitly revised via profile.
    """
    caps: list[int] = [int(user.budget)]
    if cart is not None and cart.active_max_total is not None:
        caps.append(int(cart.active_max_total))
    if requested_max_total is not None:
        caps.append(int(requested_max_total))
    return min(caps)


def update_active_max_total(cart: Cart, requested_max_total: int | None) -> int | None:
    """Persist a stricter request max_total on the cart without silently loosening it."""
    if requested_max_total is None:
        return cart.active_max_total
    req = int(requested_max_total)
    if req <= 0:
        raise AppError(
            ErrorCode.VALIDATION_ERROR,
            "max_total must be a positive whole rupee amount.",
            status_code=400,
        )
    if cart.active_max_total is None:
        cart.active_max_total = req
    else:
        cart.active_max_total = min(int(cart.active_max_total), req)
    return cart.active_max_total


def sanitize_restaurant_for_model(restaurant: Restaurant) -> RestaurantSummary:
    """Build a model-safe restaurant summary that strips raw description text."""
    return RestaurantSummary(
        id=restaurant.id,
        name=restaurant.name,
        city=restaurant.city,
        cuisine=restaurant.cuisine,
        lat=float(restaurant.lat),
        lng=float(restaurant.lng),
        rating=float(restaurant.rating),
        open_hours=restaurant.open_hours,
        is_open=bool(restaurant.is_open),
        price_band=int(restaurant.price_band),
    )


def build_dish_summary(
    dish: Dish,
    restaurant: Restaurant | None = None,
    *,
    eta_minutes: int | None = None,
) -> DishSummary:
    """Build a sanitized DishSummary safe for API responses and LLM context."""
    known, normalized = normalize_dish_allergens(dish.allergens)
    note = (
        format_allergen_note(normalized)
        if known
        else "Allergen metadata unavailable — cannot confirm suitability"
    )
    return DishSummary(
        id=dish.id,
        restaurant_id=dish.restaurant_id,
        restaurant_name=restaurant.name if restaurant is not None else None,
        name=dish.name,
        veg_type=dish.veg_type,  # type: ignore[arg-type]
        jain_friendly=bool(dish.jain_friendly),
        spice_level=int(dish.spice_level),
        allergens=normalized,
        allergen_note=note,
        price=int(dish.price),
        prep_minutes=int(dish.prep_minutes),
        rating=float(dish.rating),
        eta_minutes=eta_minutes,
    )


def normalize_user_allergens(values: list[str] | None) -> list[str]:
    """Expose core allergen normalization helper."""
    return normalize_allergens(values)
