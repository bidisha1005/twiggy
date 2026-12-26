"""Cart input/output schemas (shared by REST and MCP add_to_cart/view_cart)."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from backend.app.core.config import VegTypeLiteral

CartActionLiteral = Literal["add", "set_quantity", "remove", "clear", "swap"]


class AddToCartInput(BaseModel):
    """Input for add_to_cart supporting add, set_quantity, remove, clear, and swap."""

    model_config = ConfigDict(extra="forbid")

    action: CartActionLiteral = Field(
        default="add",
        description="Cart mutation action: add, set_quantity, remove, clear, or swap.",
    )
    dish_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=32,
        description="Target dish ID (required for add, set_quantity, remove, swap).",
    )
    quantity: int = Field(
        default=1,
        ge=1,
        le=50,
        description="Positive integer quantity (used for add, set_quantity, swap).",
    )
    replacement_dish_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=32,
        description="Replacement dish ID (required when action='swap').",
    )
    expected_version: int | None = Field(
        default=None,
        ge=1,
        description="Optional optimistic-locking cart version check.",
    )
    max_total: int | None = Field(
        default=None,
        gt=0,
        le=100000,
        description="Optional inclusive maximum cart total cap in whole rupees.",
    )
    request_id: str | None = Field(
        default=None,
        max_length=128,
        description="Optional idempotency key for safely deduplicating retries.",
    )
    replace_cart: bool = Field(
        default=False,
        description="Only set true after explicit user confirmation to switch restaurants.",
    )

    @model_validator(mode="after")
    def _validate_by_action(self) -> AddToCartInput:
        if self.action in {"add", "set_quantity", "remove", "swap"} and not self.dish_id:
            raise ValueError(f"dish_id is required for action='{self.action}'")
        if self.action == "swap" and not self.replacement_dish_id:
            raise ValueError("replacement_dish_id is required for action='swap'")
        return self


class CartItemView(BaseModel):
    dish_id: str
    name: str
    restaurant_id: str
    restaurant_name: str
    veg_type: VegTypeLiteral
    jain_friendly: bool
    spice_level: int = Field(ge=0, le=5)
    allergens: list[str]
    allergen_note: str = ""
    unit_price: int = Field(gt=0)
    prep_minutes: int = Field(gt=0)
    quantity: int = Field(gt=0)
    line_total: int = Field(gt=0)
    eligible: bool = True
    ineligible_code: str | None = None
    ineligible_reason: str | None = None


class InvalidCartItem(BaseModel):
    dish_id: str
    name: str
    code: str
    message: str


class CartResponse(BaseModel):
    ok: bool = True
    summary: str
    restaurant_id: str | None = None
    restaurant_name: str | None = None
    restaurant_is_open: bool | None = None
    items: list[CartItemView] = Field(default_factory=list)
    total: int = Field(default=0, ge=0)
    item_count: int = Field(default=0, ge=0)
    budget: int = Field(gt=0)
    active_max_total: int | None = None
    effective_cap: int = Field(gt=0)
    remaining_budget: int
    eta_minutes: int | None = None
    version: int = Field(ge=1)
    invalid_items: list[InvalidCartItem] = Field(default_factory=list)
