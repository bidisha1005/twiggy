"""Shared pytest fixtures for unit, integration, contract, and agent tests."""
from __future__ import annotations

import os
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

# Ensure test environment defaults before importing app modules.
os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("JWT_SECRET", "test-only-jwt-secret-0123456789abcdefghijklmnopqrstuvwxyz")

from backend.app.core.config import get_settings, normalize_database_url  # noqa: E402
from backend.app.core.db import Base, get_db  # noqa: E402
from backend.app.core.ratelimit import rate_limiter  # noqa: E402
from backend.app.main import create_app  # noqa: E402
from backend.app.models import (  # noqa: F401, E402
    Cart,
    CartItem,
    Confirmation,
    Conversation,
    Dish,
    MutationRequest,
    Order,
    Restaurant,
    User,
)
from backend.app.seed import seed_database  # noqa: E402


async def _resolve_test_db_url(tmp_path_factory: pytest.TempPathFactory) -> tuple[str, bool]:
    """Use configured TEST_DATABASE_URL (PostgreSQL) when reachable; else isolated SQLite fallback."""
    explicit = os.environ.get("TEST_DATABASE_URL") or get_settings().test_database_url
    normalized = normalize_database_url(explicit)
    if normalized.startswith("postgresql"):
        try:
            probe = create_async_engine(normalized, pool_pre_ping=True)
            async with probe.connect() as conn:
                await conn.execute(text("SELECT 1"))
            await probe.dispose()
            return normalized, True
        except Exception:
            if os.environ.get("REQUIRE_POSTGRES") == "1":
                raise
    # Fallback allows deterministic local checks when PostgreSQL service isn't started.
    db_file: Path = tmp_path_factory.mktemp("twiggy_test_db") / "test.sqlite3"
    return f"sqlite+aiosqlite:///{db_file}", False


@pytest_asyncio.fixture(scope="session")
async def test_db_info(tmp_path_factory: pytest.TempPathFactory) -> tuple[str, bool]:
    return await _resolve_test_db_url(tmp_path_factory)


@pytest_asyncio.fixture(scope="session")
async def test_engine(test_db_info: tuple[str, bool]):
    db_url, _is_pg = test_db_info
    engine = create_async_engine(db_url, future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)

    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        await seed_database(session)

    yield engine
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


@pytest_asyncio.fixture
async def db_session(test_engine) -> AsyncIterator[AsyncSession]:
    factory = async_sessionmaker(bind=test_engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session


@pytest_asyncio.fixture
async def client(test_engine) -> AsyncIterator[AsyncClient]:
    rate_limiter.reset()
    app = create_app()
    factory = async_sessionmaker(bind=test_engine, class_=AsyncSession, expire_on_commit=False)

    async def override_get_db() -> AsyncIterator[AsyncSession]:
        async with factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://localhost:8000") as ac:
        yield ac
    app.dependency_overrides.clear()
