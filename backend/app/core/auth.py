"""Password hashing (Argon2id), JWT tokens, cookie/CSRF helpers, and auth dependencies."""
from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlsplit

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from fastapi import Depends, Request, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.config import get_settings
from backend.app.core.db import get_db
from backend.app.core.errors import AppError, ErrorCode
from backend.app.models.user import User

_hasher = PasswordHasher(time_cost=2, memory_cost=65536, parallelism=2)
JWT_ALGORITHM = "HS256"


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    if not password_hash:
        return False
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, InvalidHashError):
        return False


def generate_confirmation_token() -> str:
    """Generate an opaque high-entropy confirmation token."""
    return secrets.token_urlsafe(32)


def hash_confirmation_token(token: str) -> str:
    """Compute SHA-256 hex digest of an opaque confirmation token."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_access_token(
    user: User,
    *,
    ttl_seconds: int | None = None,
    expires_at: datetime | None = None,
) -> str:
    settings = get_settings()
    now = utc_now()
    if expires_at is not None:
        exp = ensure_utc(expires_at)
    else:
        ttl = ttl_seconds
        if ttl is None:
            ttl = (
                settings.eval_token_ttl_seconds
                if user.kind == "eval"
                else settings.guest_token_ttl_seconds
                if user.kind in {"guest", "persona"}
                else settings.access_token_ttl_seconds
            )
        exp = now + timedelta(seconds=ttl)

    payload: dict[str, Any] = {
        "sub": str(user.id),
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
        "jti": secrets.token_urlsafe(12),
        "ver": user.token_version,
        "kind": user.kind,
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=JWT_ALGORITHM)


def decode_access_token(token: str) -> dict[str, Any]:
    settings = get_settings()
    if not token or not isinstance(token, str):
        raise AppError(
            ErrorCode.UNAUTHORIZED,
            "Missing bearer token.",
            status_code=401,
        )
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[JWT_ALGORITHM],
            issuer=settings.jwt_issuer,
            audience=settings.jwt_audience,
            options={"require": ["sub", "iss", "aud", "iat", "exp", "ver"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise AppError(
            ErrorCode.UNAUTHORIZED,
            "Authentication token has expired.",
            status_code=401,
        ) from exc
    except jwt.PyJWTError as exc:
        raise AppError(
            ErrorCode.UNAUTHORIZED,
            "Invalid authentication token.",
            status_code=401,
        ) from exc
    return payload


def extract_bearer_token(authorization_header: str | None) -> str | None:
    if not authorization_header:
        return None
    parts = authorization_header.strip().split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    token = parts[1].strip()
    return token or None


async def verify_access_token(db: AsyncSession, token: str) -> User:
    payload = decode_access_token(token)
    try:
        user_id = uuid.UUID(str(payload["sub"]))
    except ValueError as exc:
        raise AppError(
            ErrorCode.UNAUTHORIZED,
            "Invalid token subject.",
            status_code=401,
        ) from exc

    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if user is None:
        raise AppError(
            ErrorCode.UNAUTHORIZED,
            "Authentication identity not found.",
            status_code=401,
        )
    if user.token_version != int(payload["ver"]):
        raise AppError(
            ErrorCode.UNAUTHORIZED,
            "Authentication session has been revoked.",
            status_code=401,
        )
    if user.expires_at is not None and ensure_utc(user.expires_at) <= utc_now():
        raise AppError(
            ErrorCode.UNAUTHORIZED,
            "Temporary authentication session has expired.",
            status_code=401,
        )
    return user


def set_session_cookies(response: Response, token: str) -> str:
    """Set HttpOnly session cookie and readable CSRF token cookie."""
    settings = get_settings()
    csrf_token = secrets.token_urlsafe(24)
    response.set_cookie(
        key=settings.session_cookie_name,
        value=token,
        httponly=True,
        samesite="lax",
        secure=settings.is_production,
        path="/",
        max_age=settings.access_token_ttl_seconds,
    )
    response.set_cookie(
        key=settings.csrf_cookie_name,
        value=csrf_token,
        httponly=False,
        samesite="lax",
        secure=settings.is_production,
        path="/",
        max_age=settings.access_token_ttl_seconds,
    )
    return csrf_token


def clear_session_cookies(response: Response) -> None:
    settings = get_settings()
    response.delete_cookie(key=settings.session_cookie_name, path="/")
    response.delete_cookie(key=settings.csrf_cookie_name, path="/")


def verify_csrf_for_cookie_auth(request: Request) -> None:
    """Protect cookie-authenticated state-changing browser requests against CSRF."""
    if request.method in {"GET", "HEAD", "OPTIONS"}:
        return
    # Bearer-authenticated API/MCP/eval clients are not vulnerable to cookie CSRF.
    if extract_bearer_token(request.headers.get("authorization")):
        return
    settings = get_settings()
    if settings.session_cookie_name not in request.cookies:
        return

    origin = request.headers.get("origin")
    if origin:
        normalized_origin = origin.rstrip("/")
        origin_allowed = normalized_origin in settings.allowed_origins
        if not origin_allowed and not settings.is_production:
            parsed = urlsplit(normalized_origin)
            host_header = (request.headers.get("host") or "").strip().lower()
            if (
                parsed.scheme in {"http", "https"}
                and parsed.hostname in {"localhost", "127.0.0.1", "0.0.0.0", "::1"}
                and parsed.netloc.lower() == host_header
            ):
                origin_allowed = True
        if not origin_allowed:
            raise AppError(
                ErrorCode.FORBIDDEN,
                "Request origin is not permitted.",
                status_code=403,
            )

    csrf_cookie = request.cookies.get(settings.csrf_cookie_name)
    csrf_header = request.headers.get(settings.csrf_header_name)
    if csrf_cookie and csrf_header:
        if not secrets.compare_digest(csrf_cookie, csrf_header):
            raise AppError(
                ErrorCode.FORBIDDEN,
                "Invalid CSRF token.",
                status_code=403,
            )
    elif csrf_cookie and not origin:
        # Allow cookie requests with explicit same-origin Origin header (e.g. Playwright/curl tests)
        # only when Origin matches; block missing both CSRF header and Origin.
        raise AppError(
            ErrorCode.FORBIDDEN,
            "Missing CSRF protection header or origin.",
            status_code=403,
        )


async def get_bearer_user(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> User:
    """Strict bearer-only authentication dependency (used for MCP and token-only endpoints)."""
    token = extract_bearer_token(request.headers.get("authorization"))
    if not token:
        raise AppError(
            ErrorCode.UNAUTHORIZED,
            "Authorization: Bearer <token> is required.",
            status_code=401,
        )
    return await verify_access_token(db, token)


async def get_current_user(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> User:
    """Authenticate via Authorization: Bearer header or HttpOnly session cookie."""
    settings = get_settings()
    auth_header = request.headers.get("authorization")
    if auth_header is not None:
        token = extract_bearer_token(auth_header)
        if not token:
            raise AppError(
                ErrorCode.UNAUTHORIZED,
                "Malformed Authorization header. Expected Bearer <token>.",
                status_code=401,
            )
        return await verify_access_token(db, token)

    cookie_token = request.cookies.get(settings.session_cookie_name)
    if not cookie_token:
        raise AppError(
            ErrorCode.UNAUTHORIZED,
            "Authentication required.",
            status_code=401,
        )
    verify_csrf_for_cookie_auth(request)
    return await verify_access_token(db, cookie_token)
