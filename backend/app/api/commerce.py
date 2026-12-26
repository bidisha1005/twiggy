"""REST commerce routes delegating to the same guarded services as MCP."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.auth import get_current_user
from backend.app.core.db import get_db
from backend.app.core.errors import AppError, ErrorCode
from backend.app.models.user import User
from backend.app.schemas.cart import AddToCartInput, CartResponse
from backend.app.schemas.catalogue import (
    GetMenuInput,
    GetMenuOutput,
    SearchRestaurantsInput,
    SearchRestaurantsOutput,
)
from backend.app.schemas.checkout import (
    CancelOrderOutput,
    PlaceOrderInput,
    PlaceOrderOutput,
    PreviewOrderInput,
    PreviewOrderOutput,
    TrackOrderOutput,
)
from backend.app.services import cart as cart_service
from backend.app.services import catalogue as catalogue_service
from backend.app.services import checkout as checkout_service
from backend.app.services import orders as orders_service

router = APIRouter(prefix="/api", tags=["commerce"])


@router.get("/restaurants", response_model=SearchRestaurantsOutput, status_code=200)
async def search_restaurants_route(
    query: str | None = Query(default=None, max_length=120),
    cuisine: str | None = Query(default=None, max_length=64),
    veg: bool | None = Query(default=None),
    min_rating: float | None = Query(default=None, ge=0, le=5),
    max_price: int | None = Query(default=None, gt=0, le=100000),
    max_eta_minutes: int | None = Query(default=None, gt=0, le=300),
    min_spice: int | None = Query(default=None, ge=0, le=5),
    max_spice: int | None = Query(default=None, ge=0, le=5),
    excluded_allergens: list[str] | None = Query(default=None),
    limit: int = Query(default=10, ge=1, le=50),
    cursor: str | None = Query(default=None, max_length=256),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> SearchRestaurantsOutput:
    try:
        inp = SearchRestaurantsInput(
            query=query,
            cuisine=cuisine,
            veg=veg,
            min_rating=min_rating,
            max_price=max_price,
            max_eta_minutes=max_eta_minutes,
            min_spice=min_spice,
            max_spice=max_spice,
            excluded_allergens=excluded_allergens or [],
            limit=limit,
            cursor=cursor,
        )
    except ValueError as exc:
        raise AppError(ErrorCode.VALIDATION_ERROR, str(exc), status_code=400) from exc
    return await catalogue_service.search_restaurants(db, user, inp)


@router.get(
    "/restaurants/{restaurant_id}/menu",
    response_model=GetMenuOutput,
    status_code=200,
)
async def get_menu_route(
    restaurant_id: str,
    query: str | None = Query(default=None, max_length=120),
    veg: bool | None = Query(default=None),
    min_rating: float | None = Query(default=None, ge=0, le=5),
    max_price: int | None = Query(default=None, gt=0, le=100000),
    max_eta_minutes: int | None = Query(default=None, gt=0, le=300),
    min_spice: int | None = Query(default=None, ge=0, le=5),
    max_spice: int | None = Query(default=None, ge=0, le=5),
    excluded_allergens: list[str] | None = Query(default=None),
    limit: int = Query(default=25, ge=1, le=50),
    cursor: str | None = Query(default=None, max_length=256),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> GetMenuOutput:
    try:
        inp = GetMenuInput(
            restaurant_id=restaurant_id,
            query=query,
            veg=veg,
            min_rating=min_rating,
            max_price=max_price,
            max_eta_minutes=max_eta_minutes,
            min_spice=min_spice,
            max_spice=max_spice,
            excluded_allergens=excluded_allergens or [],
            limit=limit,
            cursor=cursor,
        )
    except ValueError as exc:
        raise AppError(ErrorCode.VALIDATION_ERROR, str(exc), status_code=400) from exc
    return await catalogue_service.get_menu(db, user, inp)


@router.get("/cart", response_model=CartResponse, status_code=200)
async def view_cart_route(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> CartResponse:
    return await cart_service.view_cart(db, user)


@router.post("/cart/items", response_model=CartResponse, status_code=200)
async def mutate_cart_route(
    payload: AddToCartInput,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> CartResponse:
    return await cart_service.mutate_cart(db, user, payload)


@router.delete("/cart", response_model=CartResponse, status_code=200)
async def clear_cart_route(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> CartResponse:
    return await cart_service.mutate_cart(db, user, AddToCartInput(action="clear"))


@router.post("/orders/preview", response_model=PreviewOrderOutput, status_code=200)
async def preview_order_route(
    payload: PreviewOrderInput | None = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> PreviewOrderOutput:
    inp = payload or PreviewOrderInput()
    return await checkout_service.preview_order(db, user, inp)


@router.post("/orders", response_model=PlaceOrderOutput, status_code=200)
async def place_order_route(
    payload: PlaceOrderInput,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> PlaceOrderOutput:
    return await checkout_service.place_order(db, user, payload)


@router.get("/orders", response_model=list[TrackOrderOutput], status_code=200)
async def list_orders_route(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[TrackOrderOutput]:
    return await orders_service.list_orders(db, user)


@router.get("/orders/{order_id}", response_model=TrackOrderOutput, status_code=200)
async def track_order_route(
    order_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> TrackOrderOutput:
    return await orders_service.track_order(db, user, order_id)


@router.post("/orders/{order_id}/cancel", response_model=CancelOrderOutput, status_code=200)
async def cancel_order_route(
    order_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> CancelOrderOutput:
    return await orders_service.cancel_order(db, user, order_id)
