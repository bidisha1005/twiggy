"""Unit and seeding tests for catalogue dataset validation and idempotency."""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path

import pytest
from sqlalchemy import func, select

from backend.app.models.catalogue import Dish, Restaurant
from backend.app.seed import load_json_file, seed_database, validate_catalogue_data, verify_db_counts

DATA_DIR = Path("data")


def test_source_json_validates_all_constraints() -> None:
    restaurants = load_json_file(DATA_DIR / "restaurants.json")
    dishes = load_json_file(DATA_DIR / "dishes.json")
    summary = validate_catalogue_data(restaurants, dishes)

    assert summary["restaurants"] == 120
    assert summary["dishes"] == 3000
    assert summary["open"] == 111
    assert summary["closed"] == 9
    assert summary["spice_zero_count"] == 430
    assert set(summary["city_counts"].keys()) == {
        "Bengaluru",
        "Chennai",
        "Delhi",
        "Hyderabad",
        "Mumbai",
        "Pune",
    }
    assert all(count == 20 for count in summary["city_counts"].values())


def test_validator_rejects_bad_spice_level_and_orphans() -> None:
    restaurants = load_json_file(DATA_DIR / "restaurants.json")
    dishes = load_json_file(DATA_DIR / "dishes.json")

    bad_spice = deepcopy(dishes)
    bad_spice[0]["spice_level"] = 6
    with pytest.raises(ValueError, match="spice_level"):
        validate_catalogue_data(restaurants, bad_spice)

    bad_orphan = deepcopy(dishes)
    bad_orphan[0]["restaurant_id"] = "R999"
    with pytest.raises(ValueError, match="Orphan dishes"):
        validate_catalogue_data(restaurants, bad_orphan)

    bad_closed = deepcopy(restaurants)
    for r in bad_closed:
        r["is_open"] = True
    with pytest.raises(ValueError, match="111 open"):
        validate_catalogue_data(bad_closed, dishes)


def test_key_fixture_ids_preserved() -> None:
    restaurants = {r["id"]: r for r in load_json_file(DATA_DIR / "restaurants.json")}
    dishes = {d["id"]: d for d in load_json_file(DATA_DIR / "dishes.json")}

    assert restaurants["R001"]["city"] == "Bengaluru"
    assert restaurants["R001"]["is_open"] is True
    assert restaurants["R013"]["is_open"] is False

    assert dishes["D0001"]["restaurant_id"] == "R001"
    assert dishes["D0001"]["name"] == "Mysore Masala Dosa"
    assert dishes["D0001"]["veg_type"] == "veg"
    assert dishes["D0001"]["price"] == 343
    assert dishes["D0001"]["allergens"] == []

    assert dishes["D0002"]["veg_type"] == "nonveg"
    assert dishes["D0003"]["jain_friendly"] is True
    assert dishes["D0010"]["allergens"] == ["peanut"]
    assert dishes["D0056"]["veg_type"] == "egg"
    assert dishes["D0301"]["restaurant_id"] == "R013"
    assert "shellfish" in dishes["D0353"]["allergens"]


@pytest.mark.asyncio
async def test_seed_is_idempotent(db_session) -> None:
    first = await seed_database(db_session, DATA_DIR)
    second = await seed_database(db_session, DATA_DIR)

    assert first == second
    counts = await verify_db_counts(db_session)
    assert counts["restaurants"] == 120
    assert counts["dishes"] == 3000
    assert counts["open"] == 111
    assert counts["closed"] == 9
    assert counts["has_r001"] is True
    assert counts["has_d0001"] is True

    # Ensure zero spice dishes were stored accurately
    spice_zero = (
        await db_session.execute(select(func.count()).select_from(Dish).where(Dish.spice_level == 0))
    ).scalar_one()
    assert spice_zero == 430

    r001 = (
        await db_session.execute(select(Restaurant).where(Restaurant.id == "R001"))
    ).scalar_one()
    assert r001.city == "Bengaluru"
