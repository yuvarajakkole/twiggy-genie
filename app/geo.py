"""Distance and ETA maths, plus the city centres used to place new users."""
from __future__ import annotations

import math

from .config import settings

CITY_CENTERS = {
    "Bengaluru": (12.9716, 77.5946),
    "Mumbai": (19.0760, 72.8777),
    "Delhi": (28.6139, 77.2090),
    "Hyderabad": (17.3850, 78.4867),
    "Pune": (18.5204, 73.8567),
    "Chennai": (13.0827, 80.2707),
}

EARTH_RADIUS_KM = 6371.0


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))


def travel_minutes(lat1: float, lng1: float, lat2: float, lng2: float) -> int:
    """Minutes to ride the distance. 3 minutes per km by default (about 20 km/h)."""
    return max(1, int(round(haversine_km(lat1, lng1, lat2, lng2) * settings.travel_minutes_per_km)))


def eta_minutes(user_lat: float, user_lng: float, rest_lat: float, rest_lng: float, prep: int) -> int:
    """ETA = food prep time + distance-based travel time."""
    return int(prep) + travel_minutes(user_lat, user_lng, rest_lat, rest_lng)
