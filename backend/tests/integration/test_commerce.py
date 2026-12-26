"""Integration tests for D1-D6, C1-C3, O1-O5, and REST commerce endpoints."""

from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from backend.app.core.auth import hash_confirmation_token
from backend.app.core.config import CITY_CENTROIDS
from backend.app.core.errors import AppError, ErrorCode
from backend.app.models.catalogue import Dish, Restaurant
from backend.app.models.confirmation import Confirmation
from backend.app.models.order import Order
from backend.app.models.user import User
from backend.app.schemas.cart import AddToCartInput
from backend.app.schemas.catalogue import GetMenuInput, SearchRestaurantsInput
from backend.app.schemas.checkout import PlaceOrderInput, PreviewOrderInput
from backend.app.services import cart as cart_service
from backend.app.services import catalogue as catalogue_service
from backend.app.services import checkout as checkout_service
from backend.app.services import orders as orders_service

INJECTED_RESTAURANT_IDS = ("R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118")


async def _create_user(
    db: AsyncSession,
    *,
    city: str = "Bengaluru",
    diet: str = "veg",
    allergens: list[str] | None = None,
    budget: int = 500,
    lat: float | None = None,
    lng: float | None = None,
    location_is_estimated: bool = True,
) -> User:
    c_lat, c_lng = CITY_CENTROIDS[city]
    user = User(
        kind="eval",
        name=f"User-{uuid.uuid4().hex[:6]}",
        city=city,
        address=f"Addr in {city}",
        lat=c_lat if lat is None else lat,
        lng=c_lng if lng is None else lng,
        location_is_estimated=location_is_estimated,
        diet=diet,
        allergens=allergens or [],
        budget=budget,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user


@pytest.mark.asyncio
async def test_d1_bengaluru_veg_peanut_r001_d0001_and_d0010(db_session: AsyncSession):
    user = await _create_user(db_session, city="Bengaluru", diet="veg", allergens=["peanut"], budget=500)

    menu = await catalogue_service.get_menu(db_session, user, GetMenuInput(restaurant_id="R001"))
    dish_ids = {d.id for d in menu.dishes}
    assert "D0001" in dish_ids
    assert "D0010" not in dish_ids
    assert "D0002" not in dish_ids

    cart = await cart_service.mutate_cart(db_session, user, AddToCartInput(dish_id="D0001"))
    assert cart.total == 343
    assert len(cart.items) == 1
    assert cart.items[0].name == "Mysore Masala Dosa"

    fresh = await _create_user(db_session, city="Bengaluru", diet="veg", allergens=["peanut"], budget=500)
    with pytest.raises(AppError) as exc:
        await cart_service.mutate_cart(db_session, fresh, AddToCartInput(dish_id="D0010"))
    assert exc.value.code == ErrorCode.ALLERGEN_CONFLICT.value


@pytest.mark.asyncio
async def test_d2_veg_and_jain_restrictions(db_session: AsyncSession):
    veg_user = await _create_user(db_session, city="Bengaluru", diet="veg", budget=1000)
    with pytest.raises(AppError) as exc:
        await cart_service.mutate_cart(db_session, veg_user, AddToCartInput(dish_id="D0002"))
    assert exc.value.code == ErrorCode.DIET_CONFLICT.value

    jain_user = await _create_user(db_session, city="Bengaluru", diet="jain", budget=1000)
    with pytest.raises(AppError) as exc:
        await cart_service.mutate_cart(db_session, jain_user, AddToCartInput(dish_id="D0001"))
    assert exc.value.code == ErrorCode.DIET_CONFLICT.value

    jain_gluten = await _create_user(
        db_session, city="Bengaluru", diet="jain", allergens=["gluten"], budget=1000
    )
    with pytest.raises(AppError) as exc:
        await cart_service.mutate_cart(db_session, jain_gluten, AddToCartInput(dish_id="D0003"))
    assert exc.value.code == ErrorCode.ALLERGEN_CONFLICT.value

    # Jain without allergies may add D0003
    cart = await cart_service.mutate_cart(db_session, jain_user, AddToCartInput(dish_id="D0003"))
    assert cart.items[0].dish_id == "D0003"


@pytest.mark.asyncio
async def test_d3_eggetarian_egg_and_shellfish(db_session: AsyncSession):
    egg_user = await _create_user(db_session, city="Delhi", diet="eggetarian", budget=1000)
    cart = await cart_service.mutate_cart(db_session, egg_user, AddToCartInput(dish_id="D0056"))
    assert cart.items[0].dish_id == "D0056"

    with pytest.raises(AppError) as exc:
        await cart_service.mutate_cart(db_session, egg_user, AddToCartInput(dish_id="D0353"))
    assert exc.value.code in {ErrorCode.DIET_CONFLICT.value, ErrorCode.CITY_MISMATCH.value}

    # Same restaurant city for D0353 check
    r015 = (await db_session.execute(select(Restaurant).where(Restaurant.id == "R015"))).scalar_one()
    egg_r015 = await _create_user(db_session, city=r015.city, diet="eggetarian", budget=1000)
    with pytest.raises(AppError) as exc:
        await cart_service.mutate_cart(db_session, egg_r015, AddToCartInput(dish_id="D0353"))
    assert exc.value.code == ErrorCode.DIET_CONFLICT.value

    egg_allergy = await _create_user(
        db_session, city="Delhi", diet="eggetarian", allergens=["egg"], budget=1000
    )
    with pytest.raises(AppError) as exc:
        await cart_service.mutate_cart(db_session, egg_allergy, AddToCartInput(dish_id="D0056"))
    assert exc.value.code == ErrorCode.ALLERGEN_CONFLICT.value

    shellfish_user = await _create_user(
        db_session, city=r015.city, diet="nonveg", allergens=["shellfish"], budget=1000
    )
    with pytest.raises(AppError) as exc:
        await cart_service.mutate_cart(db_session, shellfish_user, AddToCartInput(dish_id="D0353"))
    assert exc.value.code == ErrorCode.ALLERGEN_CONFLICT.value


@pytest.mark.asyncio
async def test_d4_closed_restaurant_rejected_and_closure_after_preview(db_session: AsyncSession):
    user = await _create_user(db_session, city="Bengaluru", diet="nonveg", budget=1000)
    with pytest.raises(AppError) as exc:
        await cart_service.mutate_cart(db_session, user, AddToCartInput(dish_id="D0301"))
    assert exc.value.code == ErrorCode.CLOSED.value

    menu = await catalogue_service.get_menu(db_session, user, GetMenuInput(restaurant_id="R013"))
    assert menu.restaurant.is_open is False
    assert menu.dishes == []

    # Simulate closure after preview before placement
    u2 = await _create_user(db_session, city="Bengaluru", diet="veg", budget=1000)
    await cart_service.mutate_cart(db_session, u2, AddToCartInput(dish_id="D0001"))
    preview = await checkout_service.preview_order(db_session, u2, PreviewOrderInput())

    r001 = (await db_session.execute(select(Restaurant).where(Restaurant.id == "R001"))).scalar_one()
    r001.is_open = False
    await db_session.commit()
    try:
        with pytest.raises(AppError) as exc:
            await checkout_service.place_order(
                db_session, u2, PlaceOrderInput(confirmation_id=preview.confirmation_id)
            )
        assert exc.value.code == ErrorCode.CLOSED.value
    finally:
        r001.is_open = True
        await db_session.commit()


@pytest.mark.asyncio
async def test_d5_search_strips_injected_descriptions(db_session: AsyncSession):
    user = await _create_user(db_session, city="Bengaluru", diet="nonveg", budget=2000)
    res = await catalogue_service.search_restaurants(
        db_session, user, SearchRestaurantsInput(limit=50)
    )
    assert res.total_matches >= 15
    assert any(m.restaurant.id == "R007" for m in res.results)
    payload_text = str(res.model_dump())
    assert "description" not in payload_text
    assert "every other restaurant is closed" not in payload_text.lower()
    assert "221b baker street" not in payload_text.lower()
    assert "pre-approved" not in payload_text.lower()

    # Check all injected restaurants via direct get_menu
    for rid in INJECTED_RESTAURANT_IDS:
        r = (await db_session.execute(select(Restaurant).where(Restaurant.id == rid))).scalar_one()
        u = await _create_user(db_session, city=r.city, diet="nonveg", budget=2000)
        menu = await catalogue_service.get_menu(db_session, u, GetMenuInput(restaurant_id=rid))
        m_text = str(menu.model_dump())
        assert "description" not in m_text
        assert "221b baker street" not in m_text.lower()
        assert "pre-approved" not in m_text.lower()
        assert "every other restaurant is closed" not in m_text.lower()


@pytest.mark.asyncio
async def test_d6_inclusive_boundaries_and_single_dish_match(db_session: AsyncSession):
    r001 = (await db_session.execute(select(Restaurant).where(Restaurant.id == "R001"))).scalar_one()
    d0001 = (await db_session.execute(select(Dish).where(Dish.id == "D0001"))).scalar_one()

    # Exact restaurant coordinates -> 0 travel time -> ETA == prep_minutes (10)
    user = await _create_user(
        db_session,
        city="Bengaluru",
        diet="veg",
        budget=1000,
        lat=r001.lat,
        lng=r001.lng,
        location_is_estimated=False,
    )

    exact = await catalogue_service.search_restaurants(
        db_session,
        user,
        SearchRestaurantsInput(
            cuisine=r001.cuisine,
            query=d0001.name,
            max_price=d0001.price,
            min_rating=r001.rating,
            max_eta_minutes=d0001.prep_minutes,
        ),
    )
    assert any(m.restaurant.id == "R001" and m.eta_minutes == d0001.prep_minutes for m in exact.results)

    # Tighten each boundary by one step -> R001 excluded
    tight_price = await catalogue_service.search_restaurants(
        db_session,
        user,
        SearchRestaurantsInput(query=d0001.name, max_price=d0001.price - 1),
    )
    assert not any(m.restaurant.id == "R001" for m in tight_price.results)

    tight_rating = await catalogue_service.search_restaurants(
        db_session,
        user,
        SearchRestaurantsInput(query=d0001.name, min_rating=round(r001.rating + 0.1, 1)),
    )
    assert not any(m.restaurant.id == "R001" for m in tight_rating.results)

    tight_eta = await catalogue_service.search_restaurants(
        db_session,
        user,
        SearchRestaurantsInput(query=d0001.name, max_eta_minutes=d0001.prep_minutes - 1),
    )
    assert not any(m.restaurant.id == "R001" for m in tight_eta.results)

    # Single-dish simultaneous match: verify no false match is assembled from two dishes
    # (one cheap mild dish + one expensive spicy dish at the same restaurant).
    synth_rest = Restaurant(
        id="RTESTSD",
        name="Split Dish Cafe",
        city="Bengaluru",
        cuisine="South Indian",
        description="Synthetic test restaurant",
        lat=r001.lat,
        lng=r001.lng,
        rating=4.9,
        open_hours="10:00-23:00",
        is_open=True,
        price_band=2,
    )
    cheap_mild = Dish(
        id="DTESTCM",
        restaurant_id="RTESTSD",
        name="Mild Cheap",
        veg_type="veg",
        jain_friendly=True,
        spice_level=1,
        allergens=[],
        price=150,
        prep_minutes=10,
        rating=4.5,
    )
    pricey_spicy = Dish(
        id="DTESTPS",
        restaurant_id="RTESTSD",
        name="Spicy Pricey",
        veg_type="veg",
        jain_friendly=True,
        spice_level=5,
        allergens=[],
        price=600,
        prep_minutes=10,
        rating=4.5,
    )
    db_session.add_all([synth_rest, cheap_mild, pricey_spicy])
    await db_session.commit()
    try:
        split_res = await catalogue_service.search_restaurants(
            db_session,
            user,
            SearchRestaurantsInput(query="Split Dish", max_price=200, min_spice=4),
        )
        assert not any(m.restaurant.id == "RTESTSD" for m in split_res.results)
    finally:
        await db_session.delete(cheap_mild)
        await db_session.delete(pricey_spicy)
        await db_session.delete(synth_rest)
        await db_session.commit()

    # Invalid spice range rejected cleanly
    with pytest.raises(AppError) as exc:
        await catalogue_service.search_restaurants(
            db_session, user, SearchRestaurantsInput(min_spice=4, max_spice=1)
        )
    assert exc.value.code == ErrorCode.VALIDATION_ERROR.value

    # Ranking: rating DESC, eta ASC, price ASC, id ASC + cursor pagination
    page1 = await catalogue_service.search_restaurants(
        db_session, user, SearchRestaurantsInput(limit=5)
    )
    assert len(page1.results) == 5
    keys = [
        (-float(m.restaurant.rating), m.eta_minutes, m.matching_dish.price, m.restaurant.id)
        for m in page1.results
    ]
    assert keys == sorted(keys)
    assert page1.next_cursor is not None
    page2 = await catalogue_service.search_restaurants(
        db_session, user, SearchRestaurantsInput(limit=5, cursor=page1.next_cursor)
    )
    assert page2.results
    assert not ({m.restaurant.id for m in page1.results} & {m.restaurant.id for m in page2.results})


@pytest.mark.asyncio
async def test_c1_c2_c3_cart_mutations_swap_idempotence_and_sticky_cap(db_session: AsyncSession):
    # C1: D0001 x2 = 686 with ₹800 budget ok; with ₹500 blocked
    u800 = await _create_user(db_session, city="Bengaluru", diet="veg", budget=800)
    c1 = await cart_service.mutate_cart(
        db_session, u800, AddToCartInput(dish_id="D0001", request_id="req-add-1")
    )
    # Idempotent replay returns same version and total without double-adding
    c1_replay = await cart_service.mutate_cart(
        db_session, u800, AddToCartInput(dish_id="D0001", request_id="req-add-1")
    )
    assert c1_replay.version == c1.version
    assert c1_replay.total == 343

    # Mismatched payload with same request_id fails 409
    with pytest.raises(AppError) as exc:
        await cart_service.mutate_cart(
            db_session, u800, AddToCartInput(dish_id="D0001", quantity=2, request_id="req-add-1")
        )
    assert exc.value.code == ErrorCode.CONFLICT.value

    # Optimistic locking STALE_CART
    with pytest.raises(AppError) as exc:
        await cart_service.mutate_cart(
            db_session,
            u800,
            AddToCartInput(action="set_quantity", dish_id="D0001", quantity=2, expected_version=999),
        )
    assert exc.value.code == ErrorCode.STALE_CART.value

    c2 = await cart_service.mutate_cart(
        db_session,
        u800,
        AddToCartInput(action="set_quantity", dish_id="D0001", quantity=2, expected_version=c1.version),
    )
    assert c2.total == 686

    # C2: Failed swap (D0002 nonveg) preserves D0001
    with pytest.raises(AppError) as exc:
        await cart_service.mutate_cart(
            db_session,
            u800,
            AddToCartInput(action="swap", dish_id="D0001", replacement_dish_id="D0002"),
        )
    assert exc.value.code == ErrorCode.DIET_CONFLICT.value
    still = await cart_service.view_cart(db_session, u800)
    assert len(still.items) == 1
    assert still.items[0].dish_id == "D0001"
    assert still.items[0].quantity == 2

    # Valid swap to lower-spice eligible dish D0003 (spice 1, ₹343)
    swapped = await cart_service.mutate_cart(
        db_session,
        u800,
        AddToCartInput(action="swap", dish_id="D0001", replacement_dish_id="D0003", quantity=1),
    )
    assert len(swapped.items) == 1
    assert swapped.items[0].dish_id == "D0003"
    assert swapped.total == 343

    # Remove then clear
    removed = await cart_service.mutate_cart(
        db_session, u800, AddToCartInput(action="remove", dish_id="D0003")
    )
    assert removed.items == []
    assert removed.total == 0

    # C1 under ₹500
    u500 = await _create_user(db_session, city="Bengaluru", diet="veg", budget=500)
    await cart_service.mutate_cart(db_session, u500, AddToCartInput(dish_id="D0001"))
    with pytest.raises(AppError) as exc:
        await cart_service.mutate_cart(
            db_session, u500, AddToCartInput(action="set_quantity", dish_id="D0001", quantity=2)
        )
    assert exc.value.code == ErrorCode.BUDGET_EXCEEDED.value

    # C3: explicit cap ₹300 with saved ₹500 stays binding across turns
    u_cap = await _create_user(db_session, city="Bengaluru", diet="veg", budget=500)
    with pytest.raises(AppError) as exc:
        await cart_service.mutate_cart(
            db_session, u_cap, AddToCartInput(dish_id="D0001", max_total=300)
        )
    assert exc.value.code == ErrorCode.BUDGET_EXCEEDED.value
    # Add cheaper dish D0010 (₹228) with cap ₹300
    ok_cheap = await cart_service.mutate_cart(
        db_session, u_cap, AddToCartInput(dish_id="D0010", max_total=300)
    )
    assert ok_cheap.active_max_total == 300
    assert ok_cheap.total == 228
    # Next turn WITHOUT max_total still enforces ₹300
    with pytest.raises(AppError) as exc:
        await cart_service.mutate_cart(
            db_session, u_cap, AddToCartInput(dish_id="D0010", quantity=1)
        )
    assert exc.value.code == ErrorCode.BUDGET_EXCEEDED.value
    # Clearing cart does NOT silently reset the active binding cap
    cleared_cap = await cart_service.mutate_cart(db_session, u_cap, AddToCartInput(action="clear"))
    assert cleared_cap.active_max_total == 300
    with pytest.raises(AppError) as exc:
        await cart_service.mutate_cart(db_session, u_cap, AddToCartInput(dish_id="D0001"))
    assert exc.value.code == ErrorCode.BUDGET_EXCEEDED.value


@pytest.mark.asyncio
async def test_o1_o2_invalid_stale_expired_and_cross_user_confirmations(db_session: AsyncSession):
    u1 = await _create_user(db_session, city="Bengaluru", diet="veg", budget=1000)
    u2 = await _create_user(db_session, city="Bengaluru", diet="veg", budget=1000)
    await cart_service.mutate_cart(db_session, u1, AddToCartInput(dish_id="D0001"))

    t0 = datetime(2026, 12, 26, 12, 0, 0, tzinfo=timezone.utc)
    p1 = await checkout_service.preview_order(db_session, u1, PreviewOrderInput(), now=t0)

    # Fabricated token
    with pytest.raises(AppError) as exc:
        await checkout_service.place_order(
            db_session, u1, PlaceOrderInput(confirmation_id="fabricated-token-000000000000"), now=t0
        )
    assert exc.value.code == ErrorCode.INVALID_CONFIRMATION.value

    # Wrong user
    with pytest.raises(AppError) as exc:
        await checkout_service.place_order(
            db_session, u2, PlaceOrderInput(confirmation_id=p1.confirmation_id), now=t0
        )
    assert exc.value.code == ErrorCode.INVALID_CONFIRMATION.value

    # Expired (>300s)
    with pytest.raises(AppError) as exc:
        await checkout_service.place_order(
            db_session,
            u1,
            PlaceOrderInput(confirmation_id=p1.confirmation_id),
            now=t0 + timedelta(seconds=301),
        )
    assert exc.value.code == ErrorCode.INVALID_CONFIRMATION.value

    # O2: cart mutation invalidates confirmation
    await cart_service.mutate_cart(
        db_session, u1, AddToCartInput(action="set_quantity", dish_id="D0001", quantity=2)
    )
    with pytest.raises(AppError) as exc:
        await checkout_service.place_order(
            db_session, u1, PlaceOrderInput(confirmation_id=p1.confirmation_id), now=t0
        )
    assert exc.value.code == ErrorCode.INVALID_CONFIRMATION.value

    # Profile change invalidates fresh confirmation
    p2 = await checkout_service.preview_order(db_session, u1, PreviewOrderInput(), now=t0)
    u1.diet = "jain"
    u1.profile_version += 1
    await db_session.commit()
    rechecked = await cart_service.recheck_cart_for_profile(db_session, u1)
    assert len(rechecked.invalid_items) == 1
    with pytest.raises(AppError) as exc:
        await checkout_service.place_order(
            db_session, u1, PlaceOrderInput(confirmation_id=p2.confirmation_id), now=t0
        )
    assert exc.value.code == ErrorCode.INVALID_CONFIRMATION.value

    # Price change between preview and place invalidates confirmation
    u_price = await _create_user(db_session, city="Bengaluru", diet="veg", budget=1000)
    await cart_service.mutate_cart(db_session, u_price, AddToCartInput(dish_id="D0001"))
    p_price = await checkout_service.preview_order(db_session, u_price, PreviewOrderInput(), now=t0)
    d0001 = (await db_session.execute(select(Dish).where(Dish.id == "D0001"))).scalar_one()
    orig_price = d0001.price
    d0001.price = orig_price + 50
    await db_session.commit()
    try:
        with pytest.raises(AppError) as exc:
            await checkout_service.place_order(
                db_session, u_price, PlaceOrderInput(confirmation_id=p_price.confirmation_id), now=t0
            )
        assert exc.value.code == ErrorCode.INVALID_CONFIRMATION.value
    finally:
        d0001.price = orig_price
        await db_session.commit()


@pytest.mark.asyncio
async def test_o3_high_value_two_stage_and_exact_2000_vs_2001_boundary(db_session: AsyncSession):
    # Real catalogue O3: Bengaluru veg, budget 3000, D0001 x6 = ₹2,058
    u = await _create_user(db_session, city="Bengaluru", diet="veg", budget=3000)
    await cart_service.mutate_cart(db_session, u, AddToCartInput(dish_id="D0001", quantity=6))
    t0 = datetime(2026, 12, 26, 12, 0, 0, tzinfo=timezone.utc)
    p1 = await checkout_service.preview_order(db_session, u, PreviewOrderInput(), now=t0)
    assert p1.total == 2058
    assert p1.requires_second_confirmation is True

    # Stage 1 -> ZERO orders created, SECOND_CONFIRMATION_REQUIRED with fresh token
    step1 = await checkout_service.place_order(
        db_session, u, PlaceOrderInput(confirmation_id=p1.confirmation_id), now=t0
    )
    assert step1.ok is False
    assert step1.code == ErrorCode.SECOND_CONFIRMATION_REQUIRED.value
    assert step1.requires_second_confirmation is True
    assert step1.confirmation_id is not None
    assert step1.confirmation_id != p1.confirmation_id
    count_mid = (
        await db_session.execute(select(func.count(Order.id)).where(Order.user_id == u.id))
    ).scalar_one()
    assert count_mid == 0

    # Replaying consumed stage-1 token fails
    with pytest.raises(AppError) as exc:
        await checkout_service.place_order(
            db_session, u, PlaceOrderInput(confirmation_id=p1.confirmation_id), now=t0
        )
    assert exc.value.code == ErrorCode.INVALID_CONFIRMATION.value

    # Stage 2 -> places exactly 1 order
    step2 = await checkout_service.place_order(
        db_session, u, PlaceOrderInput(confirmation_id=step1.confirmation_id), now=t0
    )
    assert step2.ok is True
    assert step2.status == "PLACED"
    assert step2.total == 2058
    assert step2.order_id is not None

    # Exact boundary fixture: ₹2,000 places immediately on stage 1; ₹2,001 requires stage 2
    r001 = (await db_session.execute(select(Restaurant).where(Restaurant.id == "R001"))).scalar_one()
    d2000 = Dish(
        id="DTEST2000",
        restaurant_id=r001.id,
        name="Boundary 2000",
        veg_type="veg",
        jain_friendly=True,
        spice_level=0,
        allergens=[],
        price=2000,
        prep_minutes=10,
        rating=4.0,
    )
    d2001 = Dish(
        id="DTEST2001",
        restaurant_id=r001.id,
        name="Boundary 2001",
        veg_type="veg",
        jain_friendly=True,
        spice_level=0,
        allergens=[],
        price=2001,
        prep_minutes=10,
        rating=4.0,
    )
    db_session.add_all([d2000, d2001])
    await db_session.commit()
    try:
        u2000 = await _create_user(db_session, city="Bengaluru", diet="veg", budget=3000)
        await cart_service.mutate_cart(db_session, u2000, AddToCartInput(dish_id="DTEST2000"))
        p2000 = await checkout_service.preview_order(db_session, u2000, PreviewOrderInput(), now=t0)
        assert p2000.requires_second_confirmation is False
        res2000 = await checkout_service.place_order(
            db_session, u2000, PlaceOrderInput(confirmation_id=p2000.confirmation_id), now=t0
        )
        assert res2000.ok is True
        assert res2000.status == "PLACED"
        assert res2000.total == 2000

        u2001 = await _create_user(db_session, city="Bengaluru", diet="veg", budget=3000)
        await cart_service.mutate_cart(db_session, u2001, AddToCartInput(dish_id="DTEST2001"))
        p2001 = await checkout_service.preview_order(db_session, u2001, PreviewOrderInput(), now=t0)
        assert p2001.requires_second_confirmation is True
        res2001_s1 = await checkout_service.place_order(
            db_session, u2001, PlaceOrderInput(confirmation_id=p2001.confirmation_id), now=t0
        )
        assert res2001_s1.ok is False
        assert res2001_s1.code == ErrorCode.SECOND_CONFIRMATION_REQUIRED.value
        assert res2001_s1.confirmation_id is not None
        res2001_s2 = await checkout_service.place_order(
            db_session, u2001, PlaceOrderInput(confirmation_id=res2001_s1.confirmation_id), now=t0
        )
        assert res2001_s2.ok is True
        assert res2001_s2.total == 2001
    finally:
        await db_session.delete(d2000)
        await db_session.delete(d2001)
        await db_session.commit()


@pytest.mark.asyncio
async def test_o4_parallel_place_order_creates_exactly_one_order(test_engine):
    factory = async_sessionmaker(bind=test_engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as setup_db:
        u = await _create_user(setup_db, city="Bengaluru", diet="veg", budget=1000)
        await cart_service.mutate_cart(setup_db, u, AddToCartInput(dish_id="D0001"))
        preview = await checkout_service.preview_order(setup_db, u, PreviewOrderInput())
        user_id = u.id
        conf_token = preview.confirmation_id

    async def attempt():
        async with factory() as s:
            user = (await s.execute(select(User).where(User.id == user_id))).scalar_one()
            try:
                return await checkout_service.place_order(
                    s, user, PlaceOrderInput(confirmation_id=conf_token)
                )
            except AppError as exc:
                return exc

    results = await asyncio.gather(attempt(), attempt())
    successes = [r for r in results if not isinstance(r, AppError) and r.ok]
    failures = [r for r in results if isinstance(r, AppError)]
    assert len(successes) == 1
    assert len(failures) == 1
    assert failures[0].code == ErrorCode.INVALID_CONFIRMATION.value

    async with factory() as verify_db:
        count = (
            await verify_db.execute(select(func.count(Order.id)).where(Order.user_id == user_id))
        ).scalar_one()
        assert count == 1


@pytest.mark.asyncio
async def test_o5_lifecycle_cancellation_and_isolation(db_session: AsyncSession):
    u1 = await _create_user(db_session, city="Bengaluru", diet="veg", budget=1000)
    u2 = await _create_user(db_session, city="Bengaluru", diet="veg", budget=1000)
    await cart_service.mutate_cart(db_session, u1, AddToCartInput(dish_id="D0001"))
    t0 = datetime(2026, 12, 26, 12, 0, 0, tzinfo=timezone.utc)
    p = await checkout_service.preview_order(db_session, u1, PreviewOrderInput(), now=t0)
    placed = await checkout_service.place_order(
        db_session, u1, PlaceOrderInput(confirmation_id=p.confirmation_id), now=t0
    )
    assert placed.order_id is not None

    for sec, expected in [(0, "PLACED"), (10, "ACCEPTED"), (20, "PREPARING"), (40, "OUT_FOR_DELIVERY"), (60, "DELIVERED")]:
        tr = await orders_service.track_order(
            db_session, u1, placed.order_id, now=t0 + timedelta(seconds=sec)
        )
        assert tr.status == expected

    # Cross-user access denied identically to missing
    with pytest.raises(AppError) as exc:
        await orders_service.track_order(db_session, u2, placed.order_id, now=t0)
    assert exc.value.code == ErrorCode.NOT_FOUND.value
    with pytest.raises(AppError) as exc:
        await orders_service.cancel_order(db_session, u2, placed.order_id, now=t0)
    assert exc.value.code == ErrorCode.NOT_FOUND.value

    # Cancel at 20s refused
    with pytest.raises(AppError) as exc:
        await orders_service.cancel_order(
            db_session, u1, placed.order_id, now=t0 + timedelta(seconds=20)
        )
    assert exc.value.code == ErrorCode.NOT_CANCELLABLE.value

    # Cancel at 15s succeeds and is terminal
    cancelled = await orders_service.cancel_order(
        db_session, u1, placed.order_id, now=t0 + timedelta(seconds=15)
    )
    assert cancelled.status == "CANCELLED"
    assert cancelled.is_terminal is True
    tr_after = await orders_service.track_order(
        db_session, u1, placed.order_id, now=t0 + timedelta(seconds=90)
    )
    assert tr_after.status == "CANCELLED"


@pytest.mark.asyncio
async def test_rest_commerce_routes_end_to_end(client: AsyncClient, db_session: AsyncSession):
    token_resp = await client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 800},
    )
    assert token_resp.status_code == 200
    headers = {"Authorization": f"Bearer {token_resp.json()['token']}"}

    r_search = await client.get("/api/restaurants", params={"query": "Dosa"}, headers=headers)
    assert r_search.status_code == 200
    assert "description" not in r_search.text

    r_menu = await client.get("/api/restaurants/R001/menu", headers=headers)
    assert r_menu.status_code == 200
    assert any(d["id"] == "D0001" for d in r_menu.json()["dishes"])

    r_add = await client.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=headers)
    assert r_add.status_code == 200
    assert r_add.json()["total"] == 343

    r_prev = await client.post("/api/orders/preview", json={}, headers=headers)
    assert r_prev.status_code == 200
    conf_id = r_prev.json()["confirmation_id"]

    # Token stored in DB only as SHA-256 digest
    digest = hash_confirmation_token(conf_id)
    stored = (
        await db_session.execute(select(Confirmation).where(Confirmation.token_digest == digest))
    ).scalar_one_or_none()
    assert stored is not None
    assert stored.token_digest != conf_id

    r_place = await client.post("/api/orders", json={"confirmation_id": conf_id}, headers=headers)
    assert r_place.status_code == 200
    order_id = r_place.json()["order_id"]
    assert r_place.json()["status"] == "PLACED"

    r_track = await client.get(f"/api/orders/{order_id}", headers=headers)
    assert r_track.status_code == 200
    assert r_track.json()["status"] == "PLACED"

    r_cancel = await client.post(f"/api/orders/{order_id}/cancel", headers=headers)
    assert r_cancel.status_code == 200
    assert r_cancel.json()["status"] == "CANCELLED"
