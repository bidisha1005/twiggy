"""Integration tests for auth, personas, profile updates, and exact /api/eval/token contract."""
from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from backend.app.core.auth import create_access_token, decode_access_token, utc_now
from backend.app.models.confirmation import Confirmation
from backend.app.models.user import User


@pytest.mark.asyncio
@pytest.mark.parametrize("diet", ["veg", "jain", "eggetarian", "nonveg"])
async def test_eval_token_exact_contract_all_diets(client: AsyncClient, diet: str) -> None:
    resp = await client.post(
        "/api/eval/token",
        json={"diet": diet, "allergens": ["peanuts", "dairy"], "city": "Bengaluru"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert set(data.keys()) == {"token"}
    assert isinstance(data["token"], str) and data["token"].strip()

    # Verify default budget=500, normalized allergens, and estimated city centroid
    profile = await client.get(
        "/api/profile",
        headers={"Authorization": f"Bearer {data['token']}"},
    )
    assert profile.status_code == 200
    prof = profile.json()
    assert prof["diet"] == diet
    assert prof["budget"] == 500
    assert prof["allergens"] == ["dairy", "peanut"]
    assert prof["location_is_estimated"] is True
    assert prof["city"] == "Bengaluru"


@pytest.mark.asyncio
async def test_eval_token_rejects_malformed_profiles(client: AsyncClient) -> None:
    bad_payloads = [
        {"diet": "vegan", "allergens": [], "city": "Bengaluru"},
        {"diet": "veg", "allergens": ["kryptonite"], "city": "Bengaluru"},
        {"diet": "veg", "allergens": [], "city": "Atlantis"},
        {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 0},
        {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": -100},
        {"diet": "veg", "allergens": [], "city": "Bengaluru", "extra_field": 1},
    ]
    for payload in bad_payloads:
        resp = await client.post("/api/eval/token", json=payload)
        assert resp.status_code in (400, 422), f"Expected 4xx for {payload}, got {resp.status_code}"


@pytest.mark.asyncio
async def test_a2_identical_eval_and_personas_create_four_distinct_users(
    client: AsyncClient,
) -> None:
    payload = {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}
    r1 = await client.post("/api/eval/token", json=payload)
    r2 = await client.post("/api/eval/token", json=payload)
    assert r1.status_code == 200 and r2.status_code == 200
    t1, t2 = r1.json()["token"], r2.json()["token"]
    assert t1 != t2

    u1 = (await client.get("/api/profile", headers={"Authorization": f"Bearer {t1}"})).json()["id"]
    u2 = (await client.get("/api/profile", headers={"Authorization": f"Bearer {t2}"})).json()["id"]

    p1 = await client.post("/api/auth/guest", json={"persona": "ananya"})
    p2 = await client.post("/api/auth/guest", json={"persona": "ananya"})
    assert p1.status_code == 201 and p2.status_code == 201
    u3 = p1.json()["user"]["id"]
    u4 = p2.json()["user"]["id"]

    assert len({u1, u2, u3, u4}) == 4
    assert p1.json()["user"]["suggested_message"] == "Something spicy under ₹300"


@pytest.mark.asyncio
async def test_all_three_demo_personas(client: AsyncClient) -> None:
    expected = {
        "ananya": ("Bengaluru", "veg", ["peanut"], 300),
        "rahul": ("Chennai", "nonveg", ["shellfish"], 500),
        "priya": ("Mumbai", "jain", ["gluten"], 400),
    }
    for key, (city, diet, allergens, budget) in expected.items():
        resp = await client.post("/api/auth/guest", json={"persona": key})
        assert resp.status_code == 201
        user = resp.json()["user"]
        assert (user["city"], user["diet"], user["allergens"], user["budget"]) == (
            city,
            diet,
            allergens,
            budget,
        )
        assert user["location_is_estimated"] is True


@pytest.mark.asyncio
async def test_a1_signup_duplicate_logout_wrong_password_login_profile_patch(
    client: AsyncClient,
    db_session,
) -> None:
    email = f"alice-{uuid.uuid4().hex[:8]}@example.com"
    signup_resp = await client.post(
        "/api/auth/signup",
        json={
            "name": "Alice",
            "email": email,
            "password": "StrongPassword!1",
            "city": "Bengaluru",
            "diet": "veg",
            "allergens": ["peanut"],
            "budget": 600,
        },
    )
    assert signup_resp.status_code == 201
    csrf = signup_resp.json()["csrf_token"]
    assert "twiggy_session" in signup_resp.cookies

    # Duplicate signup rejected
    dup_resp = await client.post(
        "/api/auth/signup",
        json={
            "name": "Alice Two",
            "email": email.upper(),
            "password": "StrongPassword!1",
        },
    )
    assert dup_resp.status_code == 409

    # Logout with CSRF header revokes session
    logout_resp = await client.post("/api/auth/logout", headers={"X-CSRF-Token": csrf})
    assert logout_resp.status_code == 200

    # Profile access after logout must fail with 401
    old_cookie_token = signup_resp.cookies["twiggy_session"]
    revoked_resp = await client.get(
        "/api/profile",
        headers={"Authorization": f"Bearer {old_cookie_token}"},
    )
    assert revoked_resp.status_code == 401

    # Unregistered email tells the user to register first
    missing_login = await client.post(
        "/api/auth/login",
        json={"email": f"nobody-{uuid.uuid4().hex[:8]}@example.com", "password": "StrongPassword!1"},
    )
    assert missing_login.status_code == 401
    assert "register first" in missing_login.json()["message"].lower()

    # Wrong password rejected
    bad_login = await client.post(
        "/api/auth/login",
        json={"email": email, "password": "WrongPassword!9"},
    )
    assert bad_login.status_code == 401
    assert bad_login.json()["message"] == "Invalid email or password."

    # Correct login succeeds
    good_login = await client.post(
        "/api/auth/login",
        json={"email": email, "password": "StrongPassword!1"},
    )
    assert good_login.status_code == 200
    csrf2 = good_login.json()["csrf_token"]
    user_id = uuid.UUID(good_login.json()["user"]["id"])

    # CSRF check blocks cross-origin mutation
    bad_origin = await client.patch(
        "/api/profile",
        json={"address": "Evil Site"},
        headers={"Origin": "https://evil.example.com", "X-CSRF-Token": csrf2},
    )
    assert bad_origin.status_code == 403

    # Dev loopback origins (including 0.0.0.0:8000 printed by uvicorn) are allowed
    loopback_ok = await client.patch(
        "/api/profile",
        json={"address": "Loopback Check"},
        headers={"Origin": "http://0.0.0.0:8000", "X-CSRF-Token": csrf2},
    )
    assert loopback_ok.status_code == 200

    # Create a fake unconsumed confirmation to verify PATCH invalidates it
    conf = Confirmation(
        id=uuid.uuid4(),
        token_digest=uuid.uuid4().hex + uuid.uuid4().hex,
        user_id=user_id,
        cart_id=uuid.uuid4(),
        cart_version=1,
        profile_version=1,
        restaurant_id="R001",
        snapshot={},
        total_amount=343,
        stage=1,
        expires_at=utc_now() + timedelta(minutes=5),
    )
    conf_id = conf.id
    # Create cart row first if FK enforced (PostgreSQL)
    from backend.app.models.cart import Cart

    cart = Cart(id=conf.cart_id, user_id=user_id, restaurant_id="R001", version=1)
    db_session.add(cart)
    db_session.add(conf)
    await db_session.commit()

    # Valid profile PATCH updates address & coordinates, bumps profile_version, invalidates confirmation
    patch_resp = await client.patch(
        "/api/profile",
        json={
            "address": "12 MG Road, Indiranagar",
            "lat": 12.9716,
            "lng": 77.5946,
            "diet": "jain",
        },
        headers={"X-CSRF-Token": csrf2},
    )
    assert patch_resp.status_code == 200
    updated = patch_resp.json()["user"]
    assert updated["address"] == "12 MG Road, Indiranagar"
    assert updated["location_is_estimated"] is False
    assert updated["diet"] == "jain"
    assert updated["profile_version"] == 3

    db_session.expire_all()
    refreshed_conf = (
        await db_session.execute(select(Confirmation).where(Confirmation.id == conf_id))
    ).scalar_one()
    assert refreshed_conf.invalidated_at is not None


@pytest.mark.asyncio
async def test_a3_expired_and_malformed_tokens_rejected(client: AsyncClient, db_session) -> None:
    # Missing token
    assert (await client.get("/api/profile")).status_code == 401
    # Malformed token
    assert (
        await client.get("/api/profile", headers={"Authorization": "Bearer not-a-jwt"})
    ).status_code == 401
    # Missing Bearer on placeholder/mounted /mcp must return 401 without redirect
    mcp_resp = await client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        follow_redirects=False,
    )
    assert mcp_resp.status_code == 401

    # Expired token
    r = await client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": [], "city": "Bengaluru"},
    )
    token = r.json()["token"]
    payload = decode_access_token(token)
    user = (
        await db_session.execute(select(User).where(User.id == uuid.UUID(payload["sub"])))
    ).scalar_one()
    expired_token = create_access_token(user, expires_at=utc_now() - timedelta(seconds=10))
    assert (
        await client.get("/api/profile", headers={"Authorization": f"Bearer {expired_token}"})
    ).status_code == 401


@pytest.mark.asyncio
async def test_custom_allergens_allowed_in_profile_but_strict_in_eval_token(
    client: AsyncClient,
) -> None:
    guest_resp = await client.post(
        "/api/auth/guest",
        json={"city": "Bengaluru", "diet": "veg", "allergens": ["Peanuts", "Sesame", "mustard"]},
    )
    assert guest_resp.status_code == 201
    assert guest_resp.json()["user"]["allergens"] == ["mustard", "peanut", "sesame"]
    csrf = guest_resp.json()["csrf_token"]

    patch_resp = await client.patch(
        "/api/profile",
        json={"allergens": ["mushroom", "shellfish"]},
        headers={"X-CSRF-Token": csrf},
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["user"]["allergens"] == ["mushroom", "shellfish"]

    # /api/eval/token remains strict for unknown allergens
    eval_resp = await client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": ["sesame"], "city": "Bengaluru"},
    )
    assert eval_resp.status_code in (400, 422)


@pytest.mark.asyncio
async def test_unknown_api_returns_json_404_not_html(client: AsyncClient) -> None:
    resp = await client.get("/api/does-not-exist")
    assert resp.status_code == 404
    assert resp.headers["content-type"].startswith("application/json")
    assert resp.json()["code"] == "NOT_FOUND"
