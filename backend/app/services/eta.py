"""Deterministic ETA calculation using Haversine distance and parallel prep."""

from __future__ import annotations

import math
from collections.abc import Iterable

EARTH_RADIUS_KM = 6371.0
DELIVERY_SPEED_KMH = 20.0


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Return great-circle distance in kilometers between two WGS84 coordinates."""
    if lat1 == lat2 and lng1 == lng2:
        return 0.0

    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lng2 - lng1)

    a = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2.0) ** 2
    )
    a = min(1.0, max(0.0, a))
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return EARTH_RADIUS_KM * c


def travel_minutes(lat1: float, lng1: float, lat2: float, lng2: float) -> int:
    """Return travel time in whole minutes at 20 km/h (0 at identical coords)."""
    if lat1 == lat2 and lng1 == lng2:
        return 0
    dist_km = haversine_km(lat1, lng1, lat2, lng2)
    if dist_km == 0.0:
        return 0
    # Avoid tiny floating-point overshoot (e.g. 1.0000000000000002 -> 2)
    raw = (60.0 * dist_km) / DELIVERY_SPEED_KMH
    return math.ceil(raw - 1e-12)


def compute_eta_minutes(
    prep_minutes_list: Iterable[int],
    user_lat: float,
    user_lng: float,
    restaurant_lat: float,
    restaurant_lng: float,
) -> int:
    """Return ETA = max(prep_minutes) + ceil(60 * Haversine_km / 20)."""
    preps = list(prep_minutes_list)
    if not preps:
        return travel_minutes(user_lat, user_lng, restaurant_lat, restaurant_lng)
    max_prep = max(int(p) for p in preps)
    return max_prep + travel_minutes(user_lat, user_lng, restaurant_lat, restaurant_lng)
