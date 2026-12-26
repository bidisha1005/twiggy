"""Authentication routes: signup, login, guest/personas, logout."""
from __future__ import annotations

import uuid
from datetime import timedelta
from typing import cast

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.auth import (
    clear_session_cookies,
    create_access_token,
    get_current_user,
    hash_password,
    set_session_cookies,
    utc_now,
    verify_password,
)
from backend.app.core.config import (
    CITY_CENTROIDS,
    CITY_DEFAULT_ADDRESS,
    DEFAULT_BUDGET_INR,
    DEMO_PERSONAS,
    CityLiteral,
    DietLiteral,
    UserKindLiteral,
    get_settings,
)
from backend.app.core.db import get_db
from backend.app.core.errors import AppError, ErrorCode
from backend.app.core.ratelimit import client_ip, rate_limiter
from backend.app.models.user import User
from backend.app.schemas.profile import (
    AuthSessionResponse,
    GuestRequest,
    LoginRequest,
    ProfileResponse,
    SignupRequest,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


def user_to_profile(user: User, suggested_message: str | None = None) -> ProfileResponse:
    return ProfileResponse(
        id=user.id,
        kind=cast(UserKindLiteral, user.kind),
        name=user.name,
        email=user.email,
        city=cast(CityLiteral, user.city),
        address=user.address,
        lat=user.lat,
        lng=user.lng,
        location_is_estimated=user.location_is_estimated,
        diet=cast(DietLiteral, user.diet),
        allergens=list(user.allergens or []),
        budget=user.budget,
        profile_version=user.profile_version,
        suggested_message=suggested_message,
    )


def _resolve_location(
    city: str,
    address: str | None,
    lat: float | None,
    lng: float | None,
) -> tuple[str, float, float, bool]:
    if lat is not None and lng is not None:
        resolved_addr = (address or "").strip() or f"{city} (confirmed coordinates)"
        return resolved_addr, float(lat), float(lng), False
    centroid_lat, centroid_lng = CITY_CENTROIDS[city]
    resolved_addr = (address or "").strip() or CITY_DEFAULT_ADDRESS[city]
    return resolved_addr, centroid_lat, centroid_lng, True


@router.post("/signup", response_model=AuthSessionResponse, status_code=201)
async def signup(
    payload: SignupRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> AuthSessionResponse:
    settings = get_settings()
    rate_limiter.check(
        f"signup:{client_ip(request)}",
        max_requests=settings.auth_rate_limit_per_minute,
        window_seconds=60,
    )

    email = payload.email.strip().lower()
    existing = await db.execute(select(User.id).where(User.email == email))
    if existing.scalar_one_or_none() is not None:
        raise AppError(
            ErrorCode.CONFLICT,
            "An account with this email already exists.",
            status_code=409,
        )

    address, lat, lng, is_estimated = _resolve_location(
        payload.city, payload.address, payload.lat, payload.lng
    )
    user = User(
        id=uuid.uuid4(),
        kind="registered",
        name=payload.name,
        email=email,
        password_hash=hash_password(payload.password),
        city=payload.city,
        address=address,
        lat=lat,
        lng=lng,
        location_is_estimated=is_estimated,
        diet=payload.diet,
        allergens=payload.allergens,
        budget=payload.budget,
        profile_version=1,
        token_version=1,
    )
    db.add(user)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise AppError(
            ErrorCode.CONFLICT,
            "An account with this email already exists.",
            status_code=409,
        ) from exc

    await db.refresh(user)
    token = create_access_token(user)
    csrf_token = set_session_cookies(response, token)
    return AuthSessionResponse(user=user_to_profile(user), csrf_token=csrf_token)


@router.post("/login", response_model=AuthSessionResponse, status_code=200)
async def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> AuthSessionResponse:
    settings = get_settings()
    rate_limiter.check(
        f"login:{client_ip(request)}",
        max_requests=settings.auth_rate_limit_per_minute,
        window_seconds=60,
    )

    email = payload.email.strip().lower()
    result = await db.execute(select(User).where(User.email == email))
    user = result.scalar_one_or_none()
    if user is None:
        raise AppError(
            ErrorCode.UNAUTHORIZED,
            "No account found for this email. Please register first.",
            status_code=401,
        )
    if not verify_password(payload.password, user.password_hash):
        raise AppError(
            ErrorCode.UNAUTHORIZED,
            "Invalid email or password.",
            status_code=401,
        )

    token = create_access_token(user)
    csrf_token = set_session_cookies(response, token)
    return AuthSessionResponse(user=user_to_profile(user), csrf_token=csrf_token)


@router.post("/guest", response_model=AuthSessionResponse, status_code=201)
async def create_guest_or_persona(
    payload: GuestRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> AuthSessionResponse:
    settings = get_settings()
    rate_limiter.check(
        f"guest:{client_ip(request)}",
        max_requests=settings.eval_token_rate_limit_per_minute,
        window_seconds=60,
    )

    suggested_message: str | None = None
    if payload.persona:
        key = payload.persona.strip().lower()
        persona = DEMO_PERSONAS.get(key)
        if persona is None:
            raise AppError(
                ErrorCode.VALIDATION_ERROR,
                f"Unknown persona '{payload.persona}'. Allowed: ananya, rahul, priya.",
                status_code=422,
            )
        kind = "persona"
        name = str(persona["name"])
        city = str(persona["city"])
        diet = str(persona["diet"])
        allergens = list(cast(list[str], persona["allergens"]))
        budget = int(cast(int, persona["budget"]))
        suggested_message = str(persona["suggested_message"])
        address, lat, lng, is_estimated = _resolve_location(city, None, None, None)
    else:
        kind = "guest"
        city = payload.city or "Bengaluru"
        diet = payload.diet or "veg"
        allergens = list(payload.allergens or [])
        budget = payload.budget or DEFAULT_BUDGET_INR
        name = (payload.name or "").strip() or "Guest"
        address, lat, lng, is_estimated = _resolve_location(
            city, payload.address, payload.lat, payload.lng
        )

    expires_at = utc_now() + timedelta(seconds=settings.guest_token_ttl_seconds)
    user = User(
        id=uuid.uuid4(),
        kind=kind,
        name=name,
        email=None,
        password_hash=None,
        city=city,
        address=address,
        lat=lat,
        lng=lng,
        location_is_estimated=is_estimated,
        diet=diet,
        allergens=allergens,
        budget=budget,
        profile_version=1,
        token_version=1,
        expires_at=expires_at,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)

    token = create_access_token(user, expires_at=expires_at)
    csrf_token = set_session_cookies(response, token)
    return AuthSessionResponse(
        user=user_to_profile(user, suggested_message=suggested_message),
        csrf_token=csrf_token,
    )


@router.get("/personas", status_code=200)
async def list_personas() -> dict[str, list[dict[str, object]]]:
    return {"personas": list(DEMO_PERSONAS.values())}


@router.post("/logout", status_code=200)
async def logout(
    response: Response,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, bool]:
    # Revoke all existing JWTs for this identity by bumping token_version.
    user.token_version += 1
    await db.commit()
    clear_session_cookies(response)
    return {"ok": True}
