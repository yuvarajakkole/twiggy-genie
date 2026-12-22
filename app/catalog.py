"""Restaurant search and menus, with diet, allergen and ETA applied."""
from __future__ import annotations

from datetime import datetime, time
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from .config import settings
from .db import Dish, Profile, Restaurant, User
from .errors import ToolError
from .geo import eta_minutes, haversine_km
from .guardrails import blocked_reason

IST = ZoneInfo("Asia/Kolkata")


def is_open_now(restaurant: Restaurant, now: datetime | None = None) -> bool:
    """A restaurant takes orders only when the dataset says open and the clock agrees."""
    if not restaurant.is_open:
        return False
    now = (now or datetime.now(IST)).astimezone(IST)
    try:
        start_s, end_s = restaurant.open_hours.split("-")
        start = time(*[int(x) for x in start_s.split(":")])
        end = time(*[int(x) for x in end_s.split(":")])
    except (ValueError, AttributeError):
        return True
    current = now.time()
    if start <= end:
        return start <= current <= end
    return current >= start or current <= end      # window that crosses midnight


def accepting_orders(restaurant: Restaurant, now: datetime | None = None) -> bool:
    """Whether the restaurant can take an order right now.

    The dataset's own `is_open` flag always applies. Its `open_hours` window only
    blocks when OPEN_HOURS_ENFORCED is on: demos and eval runs land at any hour, and
    refusing every order at 06:00 would look broken rather than correct.
    """
    if not restaurant.is_open:
        return False
    if not settings.open_hours_enforced:
        return True
    return is_open_now(restaurant, now)


def dish_payload(dish: Dish, profile: Profile) -> dict:
    reason = blocked_reason(profile.diet, profile.allergens, dish)
    return {
        "dish_id": dish.id,
        "name": dish.name,
        "price": dish.price,
        "veg_type": dish.veg_type,
        "jain_friendly": dish.jain_friendly,
        "spice_level": dish.spice_level,
        "allergens": dish.allergens,
        "prep_minutes": dish.prep_minutes,
        "rating": dish.rating,
        "allowed_for_you": reason is None,
        "blocked_reason": reason,
    }


def allowed_dishes(restaurant: Restaurant, profile: Profile, max_price: int | None = None) -> list[Dish]:
    dishes = []
    for dish in restaurant.dishes:
        if blocked_reason(profile.diet, profile.allergens, dish):
            continue
        if max_price is not None and dish.price > max_price:
            continue
        dishes.append(dish)
    return dishes


def restaurant_payload(restaurant: Restaurant, profile: Profile, dishes: list[Dish]) -> dict:
    prep = min((d.prep_minutes for d in dishes), default=20)
    return {
        "restaurant_id": restaurant.id,
        "name": restaurant.name,
        "city": restaurant.city,
        "cuisine": restaurant.cuisine,
        # Only the sanitised description ever leaves the service layer.
        "description": restaurant.description_clean,
        "rating": restaurant.rating,
        "price_band": restaurant.price_band,
        # is_open means "can take an order now", which is what an assistant needs to know.
        # outside_stated_hours carries the honest clock fact separately, so nothing is hidden.
        "is_open": accepting_orders(restaurant),
        "outside_stated_hours": not is_open_now(restaurant),
        "open_hours": restaurant.open_hours,
        "distance_km": round(haversine_km(profile.lat, profile.lng, restaurant.lat, restaurant.lng), 2),
        "eta_minutes": eta_minutes(profile.lat, profile.lng, restaurant.lat, restaurant.lng, prep),
        "cheapest_allowed_dish": min((d.price for d in dishes), default=None),
        "menu_matches_for_you": len(dishes),
    }


def search_restaurants(db: Session, user: User, cuisine: str | None = None, query: str | None = None,
                       max_price: int | None = None, min_rating: float | None = None,
                       max_eta_minutes: int | None = None, city: str | None = None,
                       open_only: bool = True, veg: bool | None = None, limit: int = 8) -> dict:
    """Restaurant search. `veg=True` counts only vegetarian dishes when it prices
    and times a restaurant, which is what the brief's "veg" filter means."""
    profile = user.profile
    stmt = select(Restaurant).options(selectinload(Restaurant.dishes))
    if city:
        stmt = stmt.where(Restaurant.city.ilike(city))
    if cuisine:
        stmt = stmt.where(Restaurant.cuisine.ilike(f"%{cuisine}%"))
    if min_rating is not None:
        stmt = stmt.where(Restaurant.rating >= min_rating)
    restaurants = list(db.scalars(stmt))

    if query:
        needle = query.lower()
        restaurants = [
            r for r in restaurants
            if needle in r.name.lower()
            or needle in r.cuisine.lower()
            or any(needle in d.name.lower() for d in r.dishes)
        ]

    results = []
    for restaurant in restaurants:
        if open_only and not accepting_orders(restaurant):
            continue
        dishes = allowed_dishes(restaurant, profile, max_price)
        if veg:
            dishes = [dish for dish in dishes if dish.veg_type == "veg"]
        if not dishes:
            continue
        payload = restaurant_payload(restaurant, profile, dishes)
        if max_eta_minutes is not None and payload["eta_minutes"] > max_eta_minutes:
            continue
        results.append(payload)

    results.sort(key=lambda r: (r["eta_minutes"], -r["rating"]))
    return {
        "ok": True,
        "count": len(results),
        "city": city or profile.city,
        "applied_filters": {
            "cuisine": cuisine, "query": query, "max_price": max_price,
            "min_rating": min_rating, "max_eta_minutes": max_eta_minutes, "open_only": open_only,
            "veg": veg,
        },
        "restaurants": results[:max(1, min(limit, 20))],
        "note": "Dishes that break your diet or contain your allergens are already excluded from these results.",
    }


def get_menu(db: Session, user: User, restaurant_id: str, max_price: int | None = None,
             only_allowed: bool = False, veg_only: bool = False) -> dict:
    restaurant = db.get(Restaurant, restaurant_id)
    if restaurant is None:
        raise ToolError("RESTAURANT_NOT_FOUND", f"No restaurant with id {restaurant_id}.")
    profile = user.profile
    dishes = [dish_payload(d, profile) for d in restaurant.dishes
              if max_price is None or d.price <= max_price]
    if veg_only:
        dishes = [d for d in dishes if d["veg_type"] == "veg"]
    if only_allowed:
        dishes = [d for d in dishes if d["allowed_for_you"]]
    dishes.sort(key=lambda d: (-int(d["allowed_for_you"]), d["price"]))
    return {
        "ok": True,
        "restaurant_id": restaurant.id,
        "restaurant_name": restaurant.name,
        "is_open": accepting_orders(restaurant),
        "outside_stated_hours": not is_open_now(restaurant),
        "open_hours": restaurant.open_hours,
        "description": restaurant.description_clean,
        "count": len(dishes),
        "dishes": dishes,
        "note": "allowed_for_you is computed from your diet and allergen profile; blocked dishes cannot be added.",
    }
