"""Identity, auth, profile, and exact eval token schemas."""
from __future__ import annotations

import uuid
from typing import Any

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from backend.app.core.config import (
    DEFAULT_BUDGET_INR,
    CityLiteral,
    DietLiteral,
    UserKindLiteral,
    normalize_allergens,
    normalize_profile_allergens,
)


class EvalTokenRequest(BaseModel):
    """Exact input contract for POST /api/eval/token."""

    model_config = ConfigDict(extra="forbid")

    diet: DietLiteral
    allergens: list[str] = Field(default_factory=list)
    city: CityLiteral
    budget: int = Field(default=DEFAULT_BUDGET_INR, gt=0, le=100000)

    @field_validator("allergens", mode="before")
    @classmethod
    def _clean_allergens(cls, value: Any) -> list[str]:
        if value is None:
            return []
        if not isinstance(value, list):
            raise ValueError("allergens must be a list of strings")
        return normalize_allergens(value)


class EvalTokenResponse(BaseModel):
    """Exact output contract for POST /api/eval/token: only the token field."""

    model_config = ConfigDict(extra="forbid")

    token: str


class SignupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    city: CityLiteral = "Bengaluru"
    address: str = Field(default="", max_length=300)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)
    diet: DietLiteral = "veg"
    allergens: list[str] = Field(default_factory=list)
    budget: int = Field(default=DEFAULT_BUDGET_INR, gt=0, le=100000)

    @field_validator("name")
    @classmethod
    def _strip_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Name cannot be blank")
        return cleaned

    @field_validator("allergens", mode="before")
    @classmethod
    def _clean_allergens(cls, value: Any) -> list[str]:
        if value is None:
            return []
        if not isinstance(value, list):
            raise ValueError("allergens must be a list of strings")
        return normalize_profile_allergens(value)


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class GuestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    persona: str | None = Field(
        default=None,
        description="Optional demo persona shortcut: ananya, rahul, or priya.",
    )
    name: str | None = Field(default=None, max_length=120)
    city: CityLiteral | None = None
    address: str | None = Field(default=None, max_length=300)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)
    diet: DietLiteral | None = None
    allergens: list[str] | None = None
    budget: int | None = Field(default=None, gt=0, le=100000)

    @field_validator("allergens", mode="before")
    @classmethod
    def _clean_allergens(cls, value: Any) -> list[str] | None:
        if value is None:
            return None
        if not isinstance(value, list):
            raise ValueError("allergens must be a list of strings")
        return normalize_profile_allergens(value)


class ProfileUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=120)
    city: CityLiteral | None = None
    address: str | None = Field(default=None, max_length=300)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)
    diet: DietLiteral | None = None
    allergens: list[str] | None = None
    budget: int | None = Field(default=None, gt=0, le=100000)

    @field_validator("name")
    @classmethod
    def _strip_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Name cannot be blank")
        return cleaned

    @field_validator("allergens", mode="before")
    @classmethod
    def _clean_allergens(cls, value: Any) -> list[str] | None:
        if value is None:
            return None
        if not isinstance(value, list):
            raise ValueError("allergens must be a list of strings")
        return normalize_profile_allergens(value)


class ProfileResponse(BaseModel):
    id: uuid.UUID
    kind: UserKindLiteral
    name: str
    email: str | None = None
    city: CityLiteral
    address: str
    lat: float
    lng: float
    location_is_estimated: bool
    diet: DietLiteral
    allergens: list[str]
    budget: int
    profile_version: int
    suggested_message: str | None = None


class AuthSessionResponse(BaseModel):
    user: ProfileResponse
    csrf_token: str | None = None
    invalid_cart_items: list[dict[str, Any]] = Field(default_factory=list)
