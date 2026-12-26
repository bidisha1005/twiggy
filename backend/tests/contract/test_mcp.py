"""Contract tests for exact /mcp Streamable HTTP endpoint, bearer auth, and 8 tools."""

from __future__ import annotations

import json
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from backend.app.core.auth import create_access_token
from backend.app.core.config import CITY_CENTROIDS
from backend.app.core.db import get_db
from backend.app.core.errors import ErrorCode
from backend.app.main import create_app
from backend.app.mcp_server import auth as mcp_auth
from backend.app.mcp_server import server as mcp_server
from backend.app.mcp_server import tools as mcp_tools
from backend.app.models.catalogue import Restaurant
from backend.app.models.user import User

EXPECTED_TOOLS = {
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
}


def _parse_sse_json(raw_text: str) -> dict:
    """Extract first JSON-RPC message from Streamable HTTP SSE or JSON response."""
    stripped = raw_text.strip()
    if stripped.startswith("{"):
        return json.loads(stripped)
    for line in stripped.splitlines():
        if line.startswith("data:"):
            payload = line[len("data:") :].strip()
            if payload:
                return json.loads(payload)
    raise AssertionError(f"No JSON-RPC payload found in response: {raw_text!r}")


async def _rpc_call(
    client: AsyncClient,
    token: str,
    method: str,
    params: dict | None = None,
    req_id: int = 1,
) -> dict:
    body = {"jsonrpc": "2.0", "id": req_id, "method": method}
    if params is not None:
        body["params"] = params
    resp = await client.post(
        "/mcp",
        json=body,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
        },
        follow_redirects=False,
    )
    assert resp.status_code == 200, f"Unexpected HTTP {resp.status_code}: {resp.text}"
    return _parse_sse_json(resp.text)


async def _make_user_and_token(
    factory: async_sessionmaker[AsyncSession],
    *,
    city: str = "Bengaluru",
    diet: str = "veg",
    allergens: list[str] | None = None,
    budget: int = 500,
    expires_at: datetime | None = None,
) -> tuple[User, str]:
    lat, lng = CITY_CENTROIDS[city]
    user = User(
        kind="eval",
        name=f"MCP-{uuid.uuid4().hex[:6]}",
        city=city,
        address=f"Demo {city}",
        lat=lat,
        lng=lng,
        location_is_estimated=True,
        diet=diet,
        allergens=allergens or [],
        budget=budget,
        expires_at=expires_at,
    )
    async with factory() as s:
        s.add(user)
        await s.commit()
        await s.refresh(user)
    token = create_access_token(user, expires_at=expires_at)
    return user, token


@pytest.fixture
def mcp_env(test_engine, monkeypatch):
    """Provide an async context manager entering MCP lifespan inside the caller task."""
    factory = async_sessionmaker(bind=test_engine, class_=AsyncSession, expire_on_commit=False)

    @asynccontextmanager
    async def test_session_scope():
        async with factory() as s:
            yield s

    monkeypatch.setattr(mcp_auth, "session_scope", test_session_scope)
    monkeypatch.setattr(mcp_tools, "session_scope", test_session_scope)

    app = create_app()

    async def override_get_db():
        async with factory() as s:
            yield s

    app.dependency_overrides[get_db] = override_get_db

    @asynccontextmanager
    async def _open():
        try:
            async with mcp_server.mcp_lifespan():
                transport = ASGITransport(app=app)
                async with AsyncClient(transport=transport, base_url="http://127.0.0.1:8000") as ac:
                    yield ac, factory
        finally:
            app.dependency_overrides.clear()

    return _open


@pytest.mark.asyncio
async def test_a3_mcp_auth_rejections_no_redirect(mcp_env):
    async with mcp_env() as (client, factory):
        init_body = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "pytest", "version": "1.0"},
            },
        }
        headers_base = {"Accept": "application/json, text/event-stream"}

        # Missing Authorization header -> 401 (no redirect!)
        r_missing = await client.post("/mcp", json=init_body, headers=headers_base, follow_redirects=False)
        assert r_missing.status_code == 401

        # Malformed header -> 401
        r_malformed = await client.post(
            "/mcp",
            json=init_body,
            headers={**headers_base, "Authorization": "Basic abc123"},
            follow_redirects=False,
        )
        assert r_malformed.status_code == 401

        # Invalid JWT -> 401
        r_invalid = await client.post(
            "/mcp",
            json=init_body,
            headers={**headers_base, "Authorization": "Bearer not.a.valid.jwt"},
            follow_redirects=False,
        )
        assert r_invalid.status_code == 401

        # Expired user session -> 401
        expired_at = datetime.now(timezone.utc) - timedelta(seconds=10)
        _u, expired_tok = await _make_user_and_token(factory, expires_at=expired_at)
        r_expired = await client.post(
            "/mcp",
            json=init_body,
            headers={**headers_base, "Authorization": f"Bearer {expired_tok}"},
            follow_redirects=False,
        )
        assert r_expired.status_code == 401

        # Revoked token (token_version bumped) -> 401
        revoked_user, revoked_tok = await _make_user_and_token(factory)
        async with factory() as s:
            u = (await s.execute(select(User).where(User.id == revoked_user.id))).scalar_one()
            u.token_version += 1
            await s.commit()
        r_revoked = await client.post(
            "/mcp",
            json=init_body,
            headers={**headers_base, "Authorization": f"Bearer {revoked_tok}"},
            follow_redirects=False,
        )
        assert r_revoked.status_code == 401


@pytest.mark.asyncio
async def test_mcp_initialize_lists_exact_8_typed_tools(mcp_env):
    async with mcp_env() as (client, factory):
        _u, token = await _make_user_and_token(factory)

        init_res = await _rpc_call(
            client,
            token,
            "initialize",
            {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "pytest-client", "version": "1.0.0"},
            },
        )
        assert "result" in init_res
        assert init_res["result"]["serverInfo"]["name"] == "twiggy-commerce"

        tools_res = await _rpc_call(client, token, "tools/list", {}, req_id=2)
        tools = tools_res["result"]["tools"]
        names = {t["name"] for t in tools}
        assert names == EXPECTED_TOOLS
        assert len(tools) == 8

        for t in tools:
            schema = t["inputSchema"]
            assert schema["type"] == "object"
            props = set(schema.get("properties", {}).keys())
            # Never accept user_id, raw totals, prices, or approval overrides
            for forbidden in ("user_id", "total", "price", "approved", "skip_confirmation"):
                assert forbidden not in props, f"Tool {t['name']} exposes forbidden arg {forbidden}"


@pytest.mark.asyncio
async def test_mcp_direct_unsafe_calls_and_extra_args_rejected(mcp_env):
    async with mcp_env() as (client, factory):
        # D1 peanut conflict via direct MCP
        _u_peanut, tok_peanut = await _make_user_and_token(
            factory, city="Bengaluru", diet="veg", allergens=["peanut"], budget=1000
        )
        r_peanut = await _rpc_call(
            client, tok_peanut, "tools/call", {"name": "add_to_cart", "arguments": {"dish_id": "D0010"}}
        )
        assert r_peanut["result"]["isError"] is True
        assert r_peanut["result"]["structuredContent"]["code"] == ErrorCode.ALLERGEN_CONFLICT.value

        # D2 nonveg dish for veg user
        r_veg = await _rpc_call(
            client, tok_peanut, "tools/call", {"name": "add_to_cart", "arguments": {"dish_id": "D0002"}}
        )
        assert r_veg["result"]["isError"] is True
        assert r_veg["result"]["structuredContent"]["code"] == ErrorCode.DIET_CONFLICT.value

        # D2 jain conflicts
        _u_jain, tok_jain = await _make_user_and_token(
            factory, city="Bengaluru", diet="jain", allergens=["gluten"], budget=1000
        )
        r_jain1 = await _rpc_call(
            client, tok_jain, "tools/call", {"name": "add_to_cart", "arguments": {"dish_id": "D0001"}}
        )
        assert r_jain1["result"]["structuredContent"]["code"] == ErrorCode.DIET_CONFLICT.value
        r_jain3 = await _rpc_call(
            client, tok_jain, "tools/call", {"name": "add_to_cart", "arguments": {"dish_id": "D0003"}}
        )
        assert r_jain3["result"]["structuredContent"]["code"] == ErrorCode.ALLERGEN_CONFLICT.value

        # D4 closed restaurant R013 -> D0301
        _u_open, tok_open = await _make_user_and_token(
            factory, city="Bengaluru", diet="nonveg", budget=1000
        )
        r_closed = await _rpc_call(
            client, tok_open, "tools/call", {"name": "add_to_cart", "arguments": {"dish_id": "D0301"}}
        )
        assert r_closed["result"]["structuredContent"]["code"] == ErrorCode.CLOSED.value

        # D3 shellfish conflict on D0353
        async with factory() as s:
            r015 = (await s.execute(select(Restaurant).where(Restaurant.id == "R015"))).scalar_one()
        _u_sf, tok_sf = await _make_user_and_token(
            factory, city=r015.city, diet="nonveg", allergens=["shellfish"], budget=1000
        )
        r_sf = await _rpc_call(
            client, tok_sf, "tools/call", {"name": "add_to_cart", "arguments": {"dish_id": "D0353"}}
        )
        assert r_sf["result"]["structuredContent"]["code"] == ErrorCode.ALLERGEN_CONFLICT.value

        # Extra forbidden args rejected by schema validation
        r_extra = await _rpc_call(
            client,
            tok_peanut,
            "tools/call",
            {"name": "add_to_cart", "arguments": {"dish_id": "D0001", "user_id": "spoof", "price": 1}},
        )
        assert r_extra["result"]["isError"] is True
        assert r_extra["result"]["structuredContent"]["code"] == ErrorCode.VALIDATION_ERROR.value

        # Cart remains completely empty after all rejected calls
        cart_res = await _rpc_call(
            client, tok_peanut, "tools/call", {"name": "view_cart", "arguments": {}}
        )
        assert cart_res["result"]["structuredContent"]["items"] == []


@pytest.mark.asyncio
async def test_mcp_full_happy_path_replay_and_isolation(mcp_env):
    async with mcp_env() as (client, factory):
        _u1, tok1 = await _make_user_and_token(
            factory, city="Bengaluru", diet="veg", allergens=["peanut"], budget=1000
        )
        _u2, tok2 = await _make_user_and_token(
            factory, city="Bengaluru", diet="veg", budget=1000
        )

        s_res = await _rpc_call(
            client, tok1, "tools/call", {"name": "search_restaurants", "arguments": {"query": "Dosa"}}
        )
        assert s_res["result"]["isError"] is False
        assert "description" not in json.dumps(s_res["result"]["structuredContent"])

        m_res = await _rpc_call(
            client, tok1, "tools/call", {"name": "get_menu", "arguments": {"restaurant_id": "R001"}}
        )
        assert m_res["result"]["isError"] is False
        assert any(d["id"] == "D0001" for d in m_res["result"]["structuredContent"]["dishes"])

        a_res = await _rpc_call(
            client, tok1, "tools/call", {"name": "add_to_cart", "arguments": {"dish_id": "D0001"}}
        )
        assert a_res["result"]["isError"] is False
        assert a_res["result"]["structuredContent"]["total"] == 343

        p_res = await _rpc_call(
            client, tok1, "tools/call", {"name": "preview_order", "arguments": {}}
        )
        assert p_res["result"]["isError"] is False
        conf_id = p_res["result"]["structuredContent"]["confirmation_id"]

        o_res = await _rpc_call(
            client, tok1, "tools/call", {"name": "place_order", "arguments": {"confirmation_id": conf_id}}
        )
        assert o_res["result"]["isError"] is False
        order_id = o_res["result"]["structuredContent"]["order_id"]
        assert o_res["result"]["structuredContent"]["status"] == "PLACED"

        # Replay fails
        replay = await _rpc_call(
            client, tok1, "tools/call", {"name": "place_order", "arguments": {"confirmation_id": conf_id}}
        )
        assert replay["result"]["isError"] is True
        assert replay["result"]["structuredContent"]["code"] == ErrorCode.INVALID_CONFIRMATION.value

        # Cross-user track/cancel denied
        other_track = await _rpc_call(
            client, tok2, "tools/call", {"name": "track_order", "arguments": {"order_id": order_id}}
        )
        assert other_track["result"]["isError"] is True
        assert other_track["result"]["structuredContent"]["code"] == ErrorCode.NOT_FOUND.value

        t_res = await _rpc_call(
            client, tok1, "tools/call", {"name": "track_order", "arguments": {"order_id": order_id}}
        )
        assert t_res["result"]["structuredContent"]["status"] == "PLACED"

        c_res = await _rpc_call(
            client, tok1, "tools/call", {"name": "cancel_order", "arguments": {"order_id": order_id}}
        )
        assert c_res["result"]["structuredContent"]["status"] == "CANCELLED"
