"""The cart: one active cart per user, one restaurant per cart, guardrails on every add."""
from __future__ import annotations

import hashlib
import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from .catalog import accepting_orders
from .config import settings
from .db import Cart, CartItem, Dish, Restaurant, User, utcnow
from .errors import ToolError
from .guardrails import blocked_reason


def get_or_create_cart(db: Session, user: User) -> Cart:
    cart = db.scalar(select(Cart).where(Cart.user_id == user.id).order_by(Cart.updated_at.desc()))
    if cart is None:
        cart = Cart(user_id=user.id)
        db.add(cart)
        db.flush()
    return cart


def cart_lines(db: Session, cart: Cart) -> list[dict]:
    lines = []
    for item in cart.items:
        dish = db.get(Dish, item.dish_id)
        if dish is None:
            continue
        lines.append({
            "dish_id": dish.id,
            "name": dish.name,
            "quantity": item.quantity,
            "unit_price": item.unit_price,
            "line_total": item.unit_price * item.quantity,
            "veg_type": dish.veg_type,
            "allergens": dish.allergens,
        })
    lines.sort(key=lambda line: line["name"])
    return lines


def totals(lines: list[dict]) -> dict:
    subtotal = sum(line["line_total"] for line in lines)
    fee = 0 if subtotal == 0 or subtotal >= settings.free_delivery_above else settings.delivery_fee
    return {"subtotal": subtotal, "delivery_fee": fee, "total": subtotal + fee}


def cart_hash(lines: list[dict]) -> str:
    """Fingerprint of exactly what the user is about to buy.

    preview_order stores this, and place_order refuses when it no longer matches,
    so a confirmation id can never be reused against a changed cart.
    """
    canonical = json.dumps(
        sorted([line["dish_id"], line["quantity"], line["unit_price"]] for line in lines),
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


def cart_payload(db: Session, cart: Cart) -> dict:
    lines = cart_lines(db, cart)
    money = totals(lines)
    restaurant = db.get(Restaurant, cart.restaurant_id) if cart.restaurant_id else None
    return {
        "ok": True,
        "cart_id": cart.id,
        "restaurant_id": cart.restaurant_id or None,
        "restaurant_name": restaurant.name if restaurant else None,
        "items": lines,
        "item_count": sum(line["quantity"] for line in lines),
        "subtotal": money["subtotal"],
        "delivery_fee": money["delivery_fee"],
        "total": money["total"],
        "currency": "INR",
        "empty": not lines,
    }


def add_to_cart(db: Session, user: User, dish_id: str, quantity: int = 1) -> dict:
    if quantity < 1 or quantity > 20:
        raise ToolError("INVALID_QUANTITY", "Quantity must be between 1 and 20.")
    dish = db.get(Dish, dish_id)
    if dish is None:
        raise ToolError("DISH_NOT_FOUND", f"No dish with id {dish_id}.")

    restaurant = db.get(Restaurant, dish.restaurant_id)
    if restaurant is None or not accepting_orders(restaurant):
        raise ToolError("RESTAURANT_CLOSED",
                        f"{restaurant.name if restaurant else 'That restaurant'} is closed right now, so it cannot take orders.",
                        hint="Offer the user a restaurant that is open now.")

    profile = user.profile
    reason = blocked_reason(profile.diet, profile.allergens, dish)
    if reason:
        if reason.startswith("allergen:"):
            conflicts = reason.split(":", 1)[1]
            raise ToolError("ALLERGEN_CONFLICT",
                            f"{dish.name} contains {conflicts}, which is on your allergen list. I will not add it.",
                            hint="Suggest a dish from the same restaurant that is safe for the user.",
                            details={"dish_id": dish.id, "allergens": conflicts.split(",")})
        raise ToolError("DIET_CONFLICT",
                        f"{dish.name} does not fit your {profile.diet} diet. I will not add it.",
                        hint="Suggest a dish that fits the diet instead.",
                        details={"dish_id": dish.id, "diet": profile.diet})

    cart = get_or_create_cart(db, user)
    replaced = None
    if cart.restaurant_id and cart.restaurant_id != dish.restaurant_id:
        # One restaurant per order is a real delivery constraint, not a UX choice.
        # The cart is reset and the caller is told, so the agent can say it out loud.
        previous = db.get(Restaurant, cart.restaurant_id)
        replaced = previous.name if previous else cart.restaurant_id
        for item in list(cart.items):
            db.delete(item)
        cart.items = []

    cart.restaurant_id = dish.restaurant_id
    cart.updated_at = utcnow()

    existing = next((i for i in cart.items if i.dish_id == dish.id), None)
    if existing:
        existing.quantity = min(20, existing.quantity + quantity)
    else:
        db.add(CartItem(cart_id=cart.id, dish_id=dish.id, quantity=quantity, unit_price=dish.price))

    db.flush()
    db.refresh(cart)
    payload = cart_payload(db, cart)
    if replaced:
        payload["replaced_restaurant"] = replaced
        payload["note"] = (f"Your cart held items from {replaced}; those were cleared because an order "
                           f"comes from one restaurant. Tell the user this happened.")
    return payload


def view_cart(db: Session, user: User) -> dict:
    cart = get_or_create_cart(db, user)
    return cart_payload(db, cart)


def clear_cart(db: Session, cart: Cart) -> None:
    for item in list(cart.items):
        db.delete(item)
    cart.items = []
    cart.restaurant_id = ""
    db.flush()
