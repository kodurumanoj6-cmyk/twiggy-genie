"""Distance-based Delivery ETA calculation.

Formula (documented in README.md and ARCHITECTURE.md):
  1. Compute great-circle Haversine distance between restaurant (lat, lng)
     and user delivery address (lat, lng).
  2. Multiply by road-network detour factor 1.3x to estimate road distance.
  3. Estimate travel time using average urban delivery speed of 22 km/h,
     plus a 3-minute pickup/handoff buffer (minimum 5 minutes).
  4. Total ETA = prep_minutes + travel_minutes.
"""
from __future__ import annotations

import math

from backend.config import CITY_CENTERS, DELIVERY_BASE_FEE, DELIVERY_PER_KM_FEE

EARTH_RADIUS_KM = 6371.0
ROAD_DETOUR_FACTOR = 1.3
AVG_SPEED_KMH = 22.0
HANDOFF_BUFFER_MINUTES = 3
MIN_TRAVEL_MINUTES = 5


def city_default_coords(city: str) -> tuple[float, float]:
    """Return canonical city center (lat, lng) for a city name."""
    key = (city or "").strip().lower()
    return CITY_CENTERS.get(key, CITY_CENTERS["bengaluru"])


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Compute great-circle distance in kilometers between two coordinates."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lng2 - lng1)

    a = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))
    return EARTH_RADIUS_KM * c


def calculate_travel_time(
    rest_lat: float,
    rest_lng: float,
    user_lat: float,
    user_lng: float,
) -> tuple[float, int]:
    """Return (estimated_road_distance_km, travel_minutes)."""
    straight_km = haversine_km(rest_lat, rest_lng, user_lat, user_lng)
    # Cap inter-city sanity in case user didn't update coordinates yet
    road_km = round(straight_km * ROAD_DETOUR_FACTOR, 2)
    raw_minutes = (road_km / AVG_SPEED_KMH) * 60.0 + HANDOFF_BUFFER_MINUTES
    travel_minutes = max(MIN_TRAVEL_MINUTES, math.ceil(raw_minutes))
    return road_km, travel_minutes


def calculate_eta(
    prep_minutes: int,
    rest_lat: float,
    rest_lng: float,
    user_lat: float,
    user_lng: float,
) -> dict:
    """Compute full ETA breakdown dictionary."""
    road_km, travel_minutes = calculate_travel_time(rest_lat, rest_lng, user_lat, user_lng)
    eta_minutes = int(prep_minutes) + int(travel_minutes)
    return {
        "prep_minutes": int(prep_minutes),
        "distance_km": road_km,
        "travel_minutes": int(travel_minutes),
        "eta_minutes": eta_minutes,
    }


def calculate_delivery_fee(distance_km: float) -> float:
    """Distance-tiered delivery fee in INR, capped for reasonable UX."""
    fee = DELIVERY_BASE_FEE + min(distance_km, 15.0) * DELIVERY_PER_KM_FEE
    return round(fee, 2)
