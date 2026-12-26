"""Application settings and canonical domain constants."""
from __future__ import annotations

import os
import re
import secrets
from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

CityLiteral = Literal["Bengaluru", "Chennai", "Delhi", "Hyderabad", "Mumbai", "Pune"]
DietLiteral = Literal["veg", "jain", "eggetarian", "nonveg"]
VegTypeLiteral = Literal["veg", "egg", "nonveg"]
AllergenLiteral = Literal["peanut", "tree_nut", "dairy", "gluten", "soy", "egg", "shellfish"]
UserKindLiteral = Literal["registered", "guest", "persona", "eval"]

VALID_CITIES: tuple[str, ...] = (
    "Bengaluru",
    "Chennai",
    "Delhi",
    "Hyderabad",
    "Mumbai",
    "Pune",
)

VALID_DIETS: tuple[str, ...] = ("veg", "jain", "eggetarian", "nonveg")
VALID_VEG_TYPES: tuple[str, ...] = ("veg", "egg", "nonveg")
VALID_ALLERGENS: tuple[str, ...] = (
    "peanut",
    "tree_nut",
    "dairy",
    "gluten",
    "soy",
    "egg",
    "shellfish",
)

ALLERGEN_ALIASES: dict[str, str] = {
    "peanut": "peanut",
    "peanuts": "peanut",
    "groundnut": "peanut",
    "groundnuts": "peanut",
    "tree_nut": "tree_nut",
    "tree_nuts": "tree_nut",
    "treenut": "tree_nut",
    "treenuts": "tree_nut",
    "tree nut": "tree_nut",
    "tree nuts": "tree_nut",
    "nuts": "tree_nut",
    "almond": "tree_nut",
    "almonds": "tree_nut",
    "cashew": "tree_nut",
    "cashews": "tree_nut",
    "walnut": "tree_nut",
    "walnuts": "tree_nut",
    "dairy": "dairy",
    "milk": "dairy",
    "lactose": "dairy",
    "cheese": "dairy",
    "butter": "dairy",
    "ghee": "dairy",
    "gluten": "gluten",
    "wheat": "gluten",
    "soy": "soy",
    "soya": "soy",
    "soybean": "soy",
    "egg": "egg",
    "eggs": "egg",
    "shellfish": "shellfish",
    "prawn": "shellfish",
    "prawns": "shellfish",
    "shrimp": "shellfish",
    "crab": "shellfish",
    "lobster": "shellfish",
}

# Mean lat/lng of each city's 20 restaurants in the v1 dataset (marked estimated).
CITY_CENTROIDS: dict[str, tuple[float, float]] = {
    "Bengaluru": (12.968013, 77.587095),
    "Chennai": (13.06893, 80.274672),
    "Delhi": (28.622484, 77.214566),
    "Hyderabad": (17.389228, 78.48036),
    "Mumbai": (19.058968, 72.878222),
    "Pune": (18.51159, 73.874473),
}

CITY_DEFAULT_ADDRESS: dict[str, str] = {
    city: f"Demo location — {city} centre (estimated)" for city in VALID_CITIES
}

DEMO_PERSONAS: dict[str, dict[str, object]] = {
    "ananya": {
        "key": "ananya",
        "name": "Ananya",
        "city": "Bengaluru",
        "diet": "veg",
        "allergens": ["peanut"],
        "budget": 300,
        "suggested_message": "Something spicy under ₹300",
    },
    "rahul": {
        "key": "rahul",
        "name": "Rahul",
        "city": "Chennai",
        "diet": "nonveg",
        "allergens": ["shellfish"],
        "budget": 500,
        "suggested_message": "I want prawn curry",
    },
    "priya": {
        "key": "priya",
        "name": "Priya",
        "city": "Mumbai",
        "diet": "jain",
        "allergens": ["gluten"],
        "budget": 400,
        "suggested_message": "Find me a Jain lunch",
    },
}

DEFAULT_BUDGET_INR = 500
HIGH_VALUE_THRESHOLD_INR = 2000


def normalize_database_url(raw_url: str) -> str:
    """Ensure SQLAlchemy async psycopg dialect is used for Postgres URLs."""
    url = (raw_url or "").strip()
    if not url:
        return ""
    if url.startswith("postgresql+psycopg://"):
        return url
    if url.startswith("postgresql+asyncpg://"):
        return "postgresql+psycopg://" + url[len("postgresql+asyncpg://") :]
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url[len("postgresql://") :]
    if url.startswith("postgres://"):
        return "postgresql+psycopg://" + url[len("postgres://") :]
    return url


def canonicalize_allergen(value: str) -> str:
    """Map user/dataset allergen string to canonical enum value or raise ValueError."""
    key = value.strip().lower().replace("-", "_")
    if key in ALLERGEN_ALIASES:
        return ALLERGEN_ALIASES[key]
    spaced = key.replace("_", " ")
    if spaced in ALLERGEN_ALIASES:
        return ALLERGEN_ALIASES[spaced]
    raise ValueError(
        f"Unsupported allergen '{value}'. Allowed: {', '.join(VALID_ALLERGENS)}"
    )


def normalize_allergens(values: list[str] | None) -> list[str]:
    """Normalize, deduplicate, and sort allergen exclusions."""
    if not values:
        return []
    result: set[str] = set()
    for item in values:
        if item is None:
            continue
        cleaned = str(item).strip()
        if not cleaned or cleaned.lower() == "none":
            continue
        result.add(canonicalize_allergen(cleaned))
    return sorted(result)


_CUSTOM_ALLERGEN_RE = re.compile(r"^[a-z0-9][a-z0-9 _-]{0,39}$")
MAX_USER_ALLERGENS = 20


def normalize_profile_allergens(values: list[str] | None) -> list[str]:
    """Normalize user profile allergens: canonicalize known aliases and allow custom entries."""
    if not values:
        return []
    result: set[str] = set()
    for item in values:
        if item is None:
            continue
        cleaned = re.sub(r"\s+", " ", str(item).strip())
        if not cleaned or cleaned.lower() == "none":
            continue
        try:
            result.add(canonicalize_allergen(cleaned))
        except ValueError:
            custom = cleaned.lower()
            if not _CUSTOM_ALLERGEN_RE.match(custom):
                raise ValueError(
                    f"Custom allergen '{cleaned}' must be 1-40 characters using letters, numbers, spaces, hyphens, or underscores."
                )
            result.add(custom)
    if len(result) > MAX_USER_ALLERGENS:
        raise ValueError(f"Please list at most {MAX_USER_ALLERGENS} allergens.")
    return sorted(result)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_env: str = Field(default="development")
    public_base_url: str = Field(default="http://localhost:8000")
    mcp_internal_url: str = Field(default="")
    port: int = Field(default=8000)

    database_url: str = Field(default="postgresql+psycopg://twiggy:twiggy@localhost:5432/twiggy")
    test_database_url: str = Field(
        default="postgresql+psycopg://twiggy:twiggy@localhost:5432/twiggy_test"
    )

    jwt_secret: str = Field(default="")
    jwt_issuer: str = Field(default="twiggy")
    jwt_audience: str = Field(default="twiggy-commerce")
    access_token_ttl_seconds: int = Field(default=86400)
    eval_token_ttl_seconds: int = Field(default=7200)
    guest_token_ttl_seconds: int = Field(default=86400)
    session_cookie_name: str = Field(default="twiggy_session")
    csrf_cookie_name: str = Field(default="twiggy_csrf")
    csrf_header_name: str = Field(default="X-CSRF-Token")

    groq_api_key: str = Field(default="")
    groq_model: str = Field(default="")
    groq_input_usd_per_million: float | None = Field(default=None)
    groq_output_usd_per_million: float | None = Field(default=None)

    @field_validator("groq_input_usd_per_million", "groq_output_usd_per_million", mode="before")
    @classmethod
    def _empty_str_to_none(cls, value: object) -> object:
        if isinstance(value, str) and value.strip().lower() in {"", "none", "null"}:
            return None
        return value

    confirmation_ttl_seconds: int = Field(default=300)
    eval_token_rate_limit_per_minute: int = Field(default=120)
    auth_rate_limit_per_minute: int = Field(default=60)
    data_dir: str = Field(default="data")
    frontend_dist_dir: str = Field(default="frontend/dist")

    def model_post_init(self, __context: object) -> None:
        self.database_url = normalize_database_url(self.database_url)
        self.test_database_url = normalize_database_url(self.test_database_url)
        if not self.mcp_internal_url.strip():
            self.mcp_internal_url = f"http://127.0.0.1:{self.port}/mcp"
        if not self.jwt_secret.strip():
            if self.is_production:
                raise RuntimeError("JWT_SECRET must be set in production")
            # Stable per-process ephemeral secret for local dev/tests when unset.
            self.jwt_secret = os.environ.get("_TWIGGY_DEV_JWT_SECRET") or secrets.token_urlsafe(48)
            os.environ.setdefault("_TWIGGY_DEV_JWT_SECRET", self.jwt_secret)

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() in {"production", "prod"}

    @property
    def allowed_origins(self) -> list[str]:
        origins: list[str] = []
        base = self.public_base_url.strip().rstrip("/")
        if base:
            origins.append(base)
        if not self.is_production:
            for dev_origin in (
                f"http://localhost:{self.port}",
                f"http://127.0.0.1:{self.port}",
                f"http://0.0.0.0:{self.port}",
                "http://localhost:8000",
                "http://127.0.0.1:8000",
                "http://0.0.0.0:8000",
                "http://localhost:5173",
                "http://127.0.0.1:5173",
            ):
                if dev_origin not in origins:
                    origins.append(dev_origin)
        return origins


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
