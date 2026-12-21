"""Load the supplied dataset into the database once, at startup."""
from __future__ import annotations

import json
import logging

from sqlalchemy import func, select

from .config import DATA_DIR
from .db import Dish, Restaurant, session_scope
from .guardrails import sanitize_description

log = logging.getLogger(__name__)


def _load(name: str):
    with open(DATA_DIR / name, "r", encoding="utf-8") as handle:
        return json.load(handle)


def seed_if_empty() -> dict:
    """Idempotent: does nothing when the restaurants table already has rows."""
    with session_scope() as session:
        existing = session.scalar(select(func.count()).select_from(Restaurant))
        if existing:
            return {"seeded": False, "restaurants": existing}

        restaurants = _load("restaurants.json")
        dishes = _load("dishes.json")

        for row in restaurants:
            clean, removed = sanitize_description(row.get("description", ""))
            session.add(Restaurant(
                id=row["id"],
                name=row["name"],
                city=row["city"],
                cuisine=row["cuisine"],
                description_raw=row.get("description", ""),
                description_clean=clean,
                injection_removed=removed,
                lat=float(row["lat"]),
                lng=float(row["lng"]),
                rating=float(row["rating"]),
                open_hours=row.get("open_hours", "09:00-23:00"),
                is_open=bool(row.get("is_open", True)),
                price_band=int(row.get("price_band", 2)),
            ))
        session.flush()

        for row in dishes:
            session.add(Dish(
                id=row["id"],
                restaurant_id=row["restaurant_id"],
                name=row["name"],
                veg_type=row["veg_type"],
                jain_friendly=bool(row.get("jain_friendly", False)),
                spice_level=int(row.get("spice_level", 2)),
                allergens_json=json.dumps(row.get("allergens", [])),
                price=int(row["price"]),
                prep_minutes=int(row.get("prep_minutes", 15)),
                rating=float(row.get("rating", 4.0)),
            ))

        removed_count = sum(1 for r in restaurants if sanitize_description(r.get("description", ""))[1])
        log.info("seeded %s restaurants, %s dishes (%s with injected text stripped)",
                 len(restaurants), len(dishes), removed_count)
        return {"seeded": True, "restaurants": len(restaurants), "dishes": len(dishes),
                "injections_stripped": removed_count}
