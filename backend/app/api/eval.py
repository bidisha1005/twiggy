"""Exact external contract for POST /api/eval/token."""
from __future__ import annotations

import uuid
from datetime import timedelta

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.auth import create_access_token, utc_now
from backend.app.core.config import (
    CITY_CENTROIDS,
    CITY_DEFAULT_ADDRESS,
    get_settings,
)
from backend.app.core.db import get_db
from backend.app.core.ratelimit import client_ip, rate_limiter
from backend.app.models.user import User
from backend.app.schemas.profile import EvalTokenRequest, EvalTokenResponse

router = APIRouter(prefix="/api/eval", tags=["eval"])


@router.post("/token", response_model=EvalTokenResponse, status_code=200)
async def issue_eval_token(
    payload: EvalTokenRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> EvalTokenResponse:
    """Create a fresh isolated simulated user and return exactly {"token": "<jwt>"}."""
    settings = get_settings()
    rate_limiter.check(
        f"eval_token:{client_ip(request)}",
        max_requests=settings.eval_token_rate_limit_per_minute,
        window_seconds=60,
    )

    lat, lng = CITY_CENTROIDS[payload.city]
    expires_at = utc_now() + timedelta(seconds=settings.eval_token_ttl_seconds)

    user = User(
        id=uuid.uuid4(),
        kind="eval",
        name=f"Eval User ({payload.city})",
        email=None,
        password_hash=None,
        city=payload.city,
        address=CITY_DEFAULT_ADDRESS[payload.city],
        lat=lat,
        lng=lng,
        location_is_estimated=True,
        diet=payload.diet,
        allergens=payload.allergens,
        budget=payload.budget,
        profile_version=1,
        token_version=1,
        expires_at=expires_at,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)

    token = create_access_token(user, expires_at=expires_at)
    return EvalTokenResponse(token=token)
