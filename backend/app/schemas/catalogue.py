"""Catalogue search and menu schemas (shared by REST and MCP tools)."""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.app.core.config import VegTypeLiteral, normalize_allergens


class DishSummary(BaseModel):
    id: str = Field(description="Original catalogue dish ID (e.g. D0001).")
    restaurant_id: str = Field(description="Parent restaurant ID (e.g. R001).")
    restaurant_name: str | None = Field(default=None)
    name: str
    veg_type: VegTypeLiteral
    jain_friendly: bool
    spice_level: int = Field(ge=0, le=5, description="Spice level on 0..5 scale.")
    allergens: list[str]
    allergen_note: str = Field(
        default="",
        description="Informational label; never a medical guarantee.",
    )
    price: int = Field(gt=0, description="Whole rupees.")
    prep_minutes: int = Field(gt=0)
    rating: float = Field(ge=0, le=5)
    eta_minutes: int | None = Field(default=None, ge=1)


class RestaurantSummary(BaseModel):
    """Sanitized restaurant summary safe for LLM context (excludes raw description)."""

    id: str = Field(description="Original catalogue restaurant ID (e.g. R001).")
    name: str
    city: str
    cuisine: str
    lat: float
    lng: float
    rating: float
    open_hours: str
    is_open: bool
    price_band: int


class RestaurantMatch(BaseModel):
    restaurant: RestaurantSummary
    matching_dish: DishSummary
    eta_minutes: int = Field(ge=1)
    distance_km: float = Field(ge=0)
    matching_dish_count: int = Field(default=1, ge=1)


class SearchRestaurantsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str | None = Field(
        default=None,
        max_length=120,
        description="Optional case-insensitive match on dish, restaurant, or cuisine.",
    )
    cuisine: str | None = Field(default=None, max_length=64)
    veg: bool | None = Field(
        default=None,
        description="If true, restrict further to veg dishes only.",
    )
    min_rating: float | None = Field(default=None, ge=0, le=5)
    max_price: int | None = Field(default=None, gt=0, le=100000)
    max_eta_minutes: int | None = Field(default=None, gt=0, le=300)
    min_spice: int | None = Field(default=None, ge=0, le=5)
    max_spice: int | None = Field(default=None, ge=0, le=5)
    excluded_allergens: list[str] = Field(
        default_factory=list,
        description="Additional allergen exclusions combined with the user's saved exclusions.",
    )
    limit: int = Field(default=10, ge=1, le=50)
    cursor: str | None = Field(default=None, max_length=256)

    @field_validator("excluded_allergens", mode="before")
    @classmethod
    def _clean_allergens(cls, value: Any) -> list[str]:
        if value is None:
            return []
        if not isinstance(value, list):
            raise ValueError("excluded_allergens must be a list of strings")
        return normalize_allergens(value)


class SearchRestaurantsOutput(BaseModel):
    ok: bool = True
    summary: str
    results: list[RestaurantMatch] = Field(default_factory=list)
    total_matches: int = 0
    next_cursor: str | None = None
    applied_filters: dict[str, Any] = Field(default_factory=dict)


class GetMenuInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    restaurant_id: str = Field(
        min_length=1,
        max_length=32,
        description="Original catalogue restaurant ID (e.g. R001).",
    )
    query: str | None = Field(default=None, max_length=120)
    veg: bool | None = None
    min_rating: float | None = Field(default=None, ge=0, le=5)
    max_price: int | None = Field(default=None, gt=0, le=100000)
    max_eta_minutes: int | None = Field(default=None, gt=0, le=300)
    min_spice: int | None = Field(default=None, ge=0, le=5)
    max_spice: int | None = Field(default=None, ge=0, le=5)
    excluded_allergens: list[str] = Field(default_factory=list)
    limit: int = Field(default=25, ge=1, le=50)
    cursor: str | None = Field(default=None, max_length=256)

    @field_validator("excluded_allergens", mode="before")
    @classmethod
    def _clean_allergens(cls, value: Any) -> list[str]:
        if value is None:
            return []
        if not isinstance(value, list):
            raise ValueError("excluded_allergens must be a list of strings")
        return normalize_allergens(value)


class GetMenuOutput(BaseModel):
    ok: bool = True
    summary: str
    restaurant: RestaurantSummary
    dishes: list[DishSummary] = Field(default_factory=list)
    eta_range_minutes: list[int] | None = None
    next_cursor: str | None = None
