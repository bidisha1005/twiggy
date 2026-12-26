"""Checkout preview, order placement, tracking, and cancellation schemas."""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

OrderStatusLiteral = Literal[
    "PLACED",
    "ACCEPTED",
    "PREPARING",
    "OUT_FOR_DELIVERY",
    "DELIVERED",
    "CANCELLED",
]


class OrderSnapshotItem(BaseModel):
    dish_id: str
    name: str
    quantity: int = Field(gt=0)
    unit_price: int = Field(gt=0)
    line_total: int = Field(gt=0)
    veg_type: str | None = None
    jain_friendly: bool | None = None
    allergens: list[str] = Field(default_factory=list)


class OrderSnapshot(BaseModel):
    restaurant_id: str
    restaurant_name: str
    items: list[OrderSnapshotItem]
    total_amount: int = Field(gt=0)
    eta_minutes: int = Field(ge=1)
    delivery_city: str
    delivery_address: str
    location_is_estimated: bool = True


class PreviewOrderInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_total: int | None = Field(
        default=None,
        gt=0,
        le=100000,
        description="Optional inclusive maximum cart total cap in whole rupees.",
    )
    expected_version: int | None = Field(
        default=None,
        ge=1,
        description="Optional optimistic-locking cart version check.",
    )


class PreviewOrderOutput(BaseModel):
    ok: bool = True
    summary: str
    confirmation_id: str
    stage: int = Field(default=1, ge=1, le=2)
    expires_at: datetime
    snapshot: OrderSnapshot
    total: int = Field(gt=0)
    eta_minutes: int = Field(ge=1)
    cart_version: int = Field(ge=1)
    requires_second_confirmation: bool


class PlaceOrderInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirmation_id: str = Field(
        min_length=16,
        max_length=256,
        description="Opaque confirmation ID returned by preview_order (or stage 1 challenge).",
    )


class PlaceOrderOutput(BaseModel):
    ok: bool = True
    summary: str
    order_id: str | None = None
    status: OrderStatusLiteral | None = None
    total: int | None = None
    eta_minutes: int | None = None
    placed_at: datetime | None = None
    snapshot: OrderSnapshot | None = None
    requires_second_confirmation: bool = False
    code: str | None = None
    confirmation_id: str | None = None
    expires_at: datetime | None = None


class TrackOrderInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    order_id: str = Field(min_length=1, max_length=64)


class TrackOrderOutput(BaseModel):
    ok: bool = True
    summary: str
    order_id: str
    status: OrderStatusLiteral
    cancellable: bool
    is_terminal: bool
    total: int = Field(gt=0)
    eta_minutes: int = Field(ge=1)
    placed_at: datetime
    cancelled_at: datetime | None = None
    timeline: dict[str, datetime | None] = Field(default_factory=dict)
    snapshot: OrderSnapshot


class CancelOrderInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    order_id: str = Field(min_length=1, max_length=64)


class CancelOrderOutput(BaseModel):
    ok: bool = True
    summary: str
    order_id: str
    status: OrderStatusLiteral
    cancelled_at: datetime | None = None
    cancellable: bool = False
    is_terminal: bool = True
