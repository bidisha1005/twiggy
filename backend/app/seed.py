"""Idempotent catalogue validator and seeder for Twiggy Genie.

Loads ONLY restaurants.json and dishes.json (never intents.json).
Usage:
    python -m backend.app.seed
    python -m backend.app.seed --check-only
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.config import (
    VALID_ALLERGENS,
    VALID_CITIES,
    VALID_VEG_TYPES,
    get_settings,
    normalize_allergens,
)
from backend.app.core.db import dispose_engine, session_scope
from backend.app.models.catalogue import Dish, Restaurant

EXPECTED_RESTAURANTS = 120
EXPECTED_PER_CITY = 20
EXPECTED_DISHES = 3000
EXPECTED_PER_RESTAURANT = 25
EXPECTED_OPEN = 111
EXPECTED_CLOSED = 9


def load_json_file(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        raise FileNotFoundError(f"Required dataset file not found: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError(f"Expected JSON list in {path}")
    return data


def validate_catalogue_data(
    restaurants: list[dict[str, Any]],
    dishes: list[dict[str, Any]],
) -> dict[str, Any]:
    """Validate counts, IDs, enums, spice range (0..5), and relational integrity."""
    errors: list[str] = []

    if len(restaurants) != EXPECTED_RESTAURANTS:
        errors.append(f"Expected {EXPECTED_RESTAURANTS} restaurants, got {len(restaurants)}")
    if len(dishes) != EXPECTED_DISHES:
        errors.append(f"Expected {EXPECTED_DISHES} dishes, got {len(dishes)}")

    rest_ids: set[str] = set()
    dup_rest_ids: set[str] = set()
    city_counts: Counter[str] = Counter()
    open_count = 0
    closed_count = 0
    city_coords: dict[str, list[tuple[float, float]]] = {}

    for r in restaurants:
        rid = str(r.get("id", "")).strip()
        if not rid:
            errors.append("Restaurant with empty id")
            continue
        if rid in rest_ids:
            dup_rest_ids.add(rid)
        rest_ids.add(rid)

        city = r.get("city")
        if city not in VALID_CITIES:
            errors.append(f"Restaurant {rid}: invalid city {city!r}")
        else:
            city_counts[city] += 1
            city_coords.setdefault(city, []).append((float(r["lat"]), float(r["lng"])))

        if r.get("is_open") is True:
            open_count += 1
        elif r.get("is_open") is False:
            closed_count += 1
        else:
            errors.append(f"Restaurant {rid}: is_open must be bool")

        rating = r.get("rating")
        if not isinstance(rating, (int, float)) or not (0 <= rating <= 5):
            errors.append(f"Restaurant {rid}: invalid rating {rating!r}")

        price_band = r.get("price_band")
        if price_band not in (1, 2, 3):
            errors.append(f"Restaurant {rid}: invalid price_band {price_band!r}")

    if dup_rest_ids:
        errors.append(f"Duplicate restaurant IDs: {sorted(dup_rest_ids)[:5]}")
    if "R001" not in rest_ids:
        errors.append("Required restaurant R001 missing")
    if open_count != EXPECTED_OPEN:
        errors.append(f"Expected {EXPECTED_OPEN} open restaurants, got {open_count}")
    if closed_count != EXPECTED_CLOSED:
        errors.append(f"Expected {EXPECTED_CLOSED} closed restaurants, got {closed_count}")
    for city in VALID_CITIES:
        if city_counts[city] != EXPECTED_PER_CITY:
            errors.append(f"City {city}: expected {EXPECTED_PER_CITY}, got {city_counts[city]}")

    dish_ids: set[str] = set()
    dup_dish_ids: set[str] = set()
    orphan_dishes: list[str] = []
    dishes_per_rest: Counter[str] = Counter()
    valid_allergen_set = set(VALID_ALLERGENS)
    spice_zero_count = 0

    for d in dishes:
        did = str(d.get("id", "")).strip()
        if not did:
            errors.append("Dish with empty id")
            continue
        if did in dish_ids:
            dup_dish_ids.add(did)
        dish_ids.add(did)

        rid = str(d.get("restaurant_id", "")).strip()
        if rid not in rest_ids:
            orphan_dishes.append(did)
        else:
            dishes_per_rest[rid] += 1

        veg_type = d.get("veg_type")
        if veg_type not in VALID_VEG_TYPES:
            errors.append(f"Dish {did}: invalid veg_type {veg_type!r}")

        if not isinstance(d.get("jain_friendly"), bool):
            errors.append(f"Dish {did}: jain_friendly must be bool")

        # Verified schema: dishes.json uses 0..5 (430 dishes have spice_level == 0).
        spice = d.get("spice_level")
        if not isinstance(spice, int) or isinstance(spice, bool) or not (0 <= spice <= 5):
            errors.append(f"Dish {did}: spice_level must be int 0..5, got {spice!r}")
        elif spice == 0:
            spice_zero_count += 1

        price = d.get("price")
        if not isinstance(price, int) or isinstance(price, bool) or price <= 0:
            errors.append(f"Dish {did}: price must be positive int, got {price!r}")

        prep = d.get("prep_minutes")
        if not isinstance(prep, int) or isinstance(prep, bool) or prep <= 0:
            errors.append(f"Dish {did}: prep_minutes must be positive int, got {prep!r}")

        allergens_raw = d.get("allergens")
        if not isinstance(allergens_raw, list):
            errors.append(f"Dish {did}: allergens must be a list")
        else:
            try:
                normalized = normalize_allergens(allergens_raw)
                unknown = set(normalized) - valid_allergen_set
                if unknown:
                    errors.append(f"Dish {did}: unknown allergens {sorted(unknown)}")
            except ValueError as exc:
                errors.append(f"Dish {did}: {exc}")

    if dup_dish_ids:
        errors.append(f"Duplicate dish IDs: {sorted(dup_dish_ids)[:5]}")
    if orphan_dishes:
        errors.append(f"Orphan dishes referencing missing restaurant: {orphan_dishes[:5]}")
    if "D0001" not in dish_ids:
        errors.append("Required dish D0001 missing")
    for rid in rest_ids:
        if dishes_per_rest[rid] != EXPECTED_PER_RESTAURANT:
            errors.append(
                f"Restaurant {rid}: expected {EXPECTED_PER_RESTAURANT} dishes, got {dishes_per_rest[rid]}"
            )

    if errors:
        raise ValueError("Catalogue validation failed:\n- " + "\n- ".join(errors[:20]))

    centroids = {
        city: (
            round(sum(p[0] for p in pts) / len(pts), 6),
            round(sum(p[1] for p in pts) / len(pts), 6),
        )
        for city, pts in city_coords.items()
    }

    return {
        "restaurants": len(restaurants),
        "dishes": len(dishes),
        "open": open_count,
        "closed": closed_count,
        "spice_zero_count": spice_zero_count,
        "city_counts": dict(sorted(city_counts.items())),
        "centroids": centroids,
    }


def _dialect_insert(session: AsyncSession, model: Any) -> Any:
    bind = session.get_bind()
    dialect_name = bind.dialect.name if bind is not None else "postgresql"
    if dialect_name == "sqlite":
        return sqlite_insert(model)
    return pg_insert(model)


async def seed_database(session: AsyncSession, data_dir: Path | None = None) -> dict[str, Any]:
    settings = get_settings()
    base_dir = data_dir or Path(settings.data_dir)
    restaurants = load_json_file(base_dir / "restaurants.json")
    dishes = load_json_file(base_dir / "dishes.json")
    validate_catalogue_data(restaurants, dishes)

    rest_rows = [
        {
            "id": str(r["id"]).strip(),
            "name": str(r["name"]),
            "city": str(r["city"]),
            "cuisine": str(r["cuisine"]),
            "description": str(r.get("description") or ""),
            "lat": float(r["lat"]),
            "lng": float(r["lng"]),
            "rating": float(r["rating"]),
            "open_hours": str(r["open_hours"]),
            "is_open": bool(r["is_open"]),
            "price_band": int(r["price_band"]),
        }
        for r in restaurants
    ]

    r_stmt = _dialect_insert(session, Restaurant).values(rest_rows)
    r_update = {col: r_stmt.excluded[col] for col in rest_rows[0] if col != "id"}
    await session.execute(r_stmt.on_conflict_do_update(index_elements=["id"], set_=r_update))

    dish_rows = [
        {
            "id": str(d["id"]).strip(),
            "restaurant_id": str(d["restaurant_id"]).strip(),
            "name": str(d["name"]),
            "veg_type": str(d["veg_type"]),
            "jain_friendly": bool(d["jain_friendly"]),
            "spice_level": int(d["spice_level"]),
            "allergens": normalize_allergens(d["allergens"]),
            "price": int(d["price"]),
            "prep_minutes": int(d["prep_minutes"]),
            "rating": float(d["rating"]),
        }
        for d in dishes
    ]

    chunk_size = 500
    for i in range(0, len(dish_rows), chunk_size):
        chunk = dish_rows[i : i + chunk_size]
        d_stmt = _dialect_insert(session, Dish).values(chunk)
        d_update = {col: d_stmt.excluded[col] for col in chunk[0] if col != "id"}
        await session.execute(d_stmt.on_conflict_do_update(index_elements=["id"], set_=d_update))

    await session.commit()
    return await verify_db_counts(session)


async def verify_db_counts(session: AsyncSession) -> dict[str, Any]:
    rest_count = (await session.execute(select(func.count()).select_from(Restaurant))).scalar_one()
    dish_count = (await session.execute(select(func.count()).select_from(Dish))).scalar_one()
    open_count = (
        await session.execute(
            select(func.count()).select_from(Restaurant).where(Restaurant.is_open.is_(True))
        )
    ).scalar_one()
    closed_count = (
        await session.execute(
            select(func.count()).select_from(Restaurant).where(Restaurant.is_open.is_(False))
        )
    ).scalar_one()
    r001 = (await session.execute(select(Restaurant.id).where(Restaurant.id == "R001"))).scalar_one_or_none()
    d0001 = (await session.execute(select(Dish.id).where(Dish.id == "D0001"))).scalar_one_or_none()

    city_rows = (
        await session.execute(select(Restaurant.city, func.count()).group_by(Restaurant.city))
    ).all()
    city_counts = {city: count for city, count in sorted(city_rows)}

    errors: list[str] = []
    if rest_count != EXPECTED_RESTAURANTS:
        errors.append(f"DB restaurants={rest_count}, expected {EXPECTED_RESTAURANTS}")
    if dish_count != EXPECTED_DISHES:
        errors.append(f"DB dishes={dish_count}, expected {EXPECTED_DISHES}")
    if open_count != EXPECTED_OPEN:
        errors.append(f"DB open={open_count}, expected {EXPECTED_OPEN}")
    if closed_count != EXPECTED_CLOSED:
        errors.append(f"DB closed={closed_count}, expected {EXPECTED_CLOSED}")
    if r001 != "R001":
        errors.append("R001 missing in DB")
    if d0001 != "D0001":
        errors.append("D0001 missing in DB")
    for city in VALID_CITIES:
        if city_counts.get(city) != EXPECTED_PER_CITY:
            errors.append(f"DB city {city}={city_counts.get(city)}, expected {EXPECTED_PER_CITY}")

    if errors:
        raise ValueError("Database catalogue verification failed:\n- " + "\n- ".join(errors))

    return {
        "restaurants": rest_count,
        "dishes": dish_count,
        "open": open_count,
        "closed": closed_count,
        "city_counts": city_counts,
        "has_r001": True,
        "has_d0001": True,
    }


async def _main(check_only: bool) -> int:
    try:
        async with session_scope() as session:
            if check_only:
                counts = await verify_db_counts(session)
                print(f"PASS check-data: {json.dumps(counts)}")
            else:
                counts = await seed_database(session)
                print(f"PASS seed: {json.dumps(counts)}")
        return 0
    finally:
        await dispose_engine()


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed and verify Twiggy catalogue data.")
    parser.add_argument(
        "--check-only",
        action="store_true",
        help="Verify database counts without modifying data.",
    )
    args = parser.parse_args()
    sys.exit(asyncio.run(_main(args.check_only)))


if __name__ == "__main__":
    main()
