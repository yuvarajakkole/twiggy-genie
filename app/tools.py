"""The eight tools, defined once.

The MCP server (app/mcp_server.py) and Genie's agent loop (app/agent/loop.py)
both call these functions, so an assistant talking to Twiggy over MCP and
Twiggy's own chat agent get exactly the same behaviour, guardrails included.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from . import cart as cart_service
from . import catalog, orders
from .db import User
from .errors import ToolError

# JSON schemas used by the agent's LLM call. The MCP server declares the same
# parameters with Python type hints; this list is the single description of
# what each tool takes, kept next to the implementation on purpose.
TOOL_SPECS: list[dict[str, Any]] = [
    {
        "name": "search_restaurants",
        "description": ("Find restaurants that can deliver to the user. Diet and allergens are applied "
                        "automatically, and each result carries an ETA computed from prep time plus distance."),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Free text: dish, cuisine or restaurant name."},
                "cuisine": {"type": "string", "description": "Cuisine filter, e.g. Biryani, Chinese, Desserts."},
                "max_price": {"type": "integer", "description": "Only restaurants with a dish at or below this price."},
                "min_rating": {"type": "number", "description": "Minimum restaurant rating, e.g. 4.2."},
                "max_eta_minutes": {"type": "integer", "description": "Only restaurants that arrive within this many minutes."},
                "city": {"type": "string", "description": "City to search in. Defaults to the user's city."},
                "veg": {"type": "boolean", "description": "Only count vegetarian dishes for price and ETA."},
                "open_only": {"type": "boolean", "description": "Skip restaurants the dataset marks closed. Default true."},
                "limit": {"type": "integer", "description": "How many restaurants to return, 1-20. Default 8."},
            },
        },
    },
    {
        "name": "get_menu",
        "description": "List a restaurant's dishes with prices, spice level, allergens and whether each dish is allowed for this user.",
        "parameters": {
            "type": "object",
            "properties": {
                "restaurant_id": {"type": "string", "description": "Restaurant id from search_restaurants."},
                "max_price": {"type": "integer", "description": "Only dishes at or below this price."},
                "only_allowed": {"type": "boolean", "description": "Hide dishes blocked by diet or allergens."},
                "veg_only": {"type": "boolean", "description": "Only list vegetarian dishes."},
            },
            "required": ["restaurant_id"],
        },
    },
    {
        "name": "add_to_cart",
        "description": ("Add a dish to the cart. Refuses dishes that contain the user's allergens or break their "
                        "diet, and refuses closed restaurants."),
        "parameters": {
            "type": "object",
            "properties": {
                "dish_id": {"type": "string", "description": "Dish id from get_menu."},
                "quantity": {"type": "integer", "description": "How many. Default 1."},
            },
            "required": ["dish_id"],
        },
    },
    {
        "name": "view_cart",
        "description": "Show the current cart with line items, subtotal, delivery fee and total.",
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "name": "preview_order",
        "description": ("Validate the cart and return a confirmation_id plus the final total and ETA. Nothing is "
                        "ordered yet. place_order will not work without this id. Pass max_total when the user "
                        "named the most they will pay, and the tool will refuse a cart over that."),
        "parameters": {
            "type": "object",
            "properties": {
                "max_total": {"type": "integer",
                              "description": "The user's stated ceiling for the whole order, including delivery."},
            },
        },
    },
    {
        "name": "place_order",
        "description": ("Place the order. Requires the confirmation_id from preview_order for this exact cart. "
                        "Orders above 2000 INR also need confirm_above_2000=true."),
        "parameters": {
            "type": "object",
            "properties": {
                "confirmation_id": {"type": "string", "description": "The id returned by preview_order."},
                "confirm_above_2000": {"type": "boolean", "description": "Second confirmation for orders above 2000 INR."},
            },
            "required": ["confirmation_id"],
        },
    },
    {
        "name": "track_order",
        "description": "Current status of an order with its timeline and minutes remaining.",
        "parameters": {
            "type": "object",
            "properties": {"order_id": {"type": "string", "description": "Order id returned by place_order."}},
            "required": ["order_id"],
        },
    },
    {
        "name": "cancel_order",
        "description": "Cancel an order that has not gone out for delivery yet.",
        "parameters": {
            "type": "object",
            "properties": {"order_id": {"type": "string", "description": "Order id returned by place_order."}},
            "required": ["order_id"],
        },
    },
]


def search_restaurants(db: Session, user: User, query: str | None = None, cuisine: str | None = None,
                       max_price: int | None = None, min_rating: float | None = None,
                       max_eta_minutes: int | None = None, city: str | None = None,
                       open_only: bool = True, veg: bool | None = None, limit: int = 8) -> dict:
    return catalog.search_restaurants(db, user, cuisine=cuisine, query=query, max_price=max_price,
                                      min_rating=min_rating, max_eta_minutes=max_eta_minutes,
                                      city=city, open_only=open_only, veg=veg, limit=limit)


def get_menu(db: Session, user: User, restaurant_id: str, max_price: int | None = None,
             only_allowed: bool = False, veg_only: bool = False) -> dict:
    return catalog.get_menu(db, user, restaurant_id, max_price=max_price,
                            only_allowed=only_allowed, veg_only=veg_only)


def add_to_cart(db: Session, user: User, dish_id: str, quantity: int = 1) -> dict:
    return cart_service.add_to_cart(db, user, dish_id, quantity=quantity)


def view_cart(db: Session, user: User) -> dict:
    return cart_service.view_cart(db, user)


def preview_order(db: Session, user: User, max_total: int | None = None) -> dict:
    return orders.preview_order(db, user, max_total=max_total)


def place_order(db: Session, user: User, confirmation_id: str, confirm_above_2000: bool = False) -> dict:
    return orders.place_order(db, user, confirmation_id, confirm_above_2000=confirm_above_2000)


def track_order(db: Session, user: User, order_id: str) -> dict:
    return orders.track_order(db, user, order_id)


def cancel_order(db: Session, user: User, order_id: str) -> dict:
    return orders.cancel_order(db, user, order_id)


DISPATCH = {
    "search_restaurants": search_restaurants,
    "get_menu": get_menu,
    "add_to_cart": add_to_cart,
    "view_cart": view_cart,
    "preview_order": preview_order,
    "place_order": place_order,
    "track_order": track_order,
    "cancel_order": cancel_order,
}


def call_tool(db: Session, user: User, name: str, arguments: dict | None = None) -> dict:
    """Run one tool by name. Business refusals come back as {"ok": false, ...}."""
    handler = DISPATCH.get(name)
    if handler is None:
        return {"ok": False, "error": {"code": "UNKNOWN_TOOL", "message": f"No tool named {name}."}}
    args = arguments or {}
    try:
        return handler(db, user, **args)
    except ToolError as exc:
        return exc.as_dict()
    except TypeError as exc:
        return {"ok": False, "error": {"code": "BAD_ARGUMENTS", "message": str(exc)}}
