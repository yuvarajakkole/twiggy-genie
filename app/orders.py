"""Preview, place, track and cancel. The confirmation id is enforced here, in code."""
from __future__ import annotations

import hashlib
import json
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from .cart import cart_hash, cart_lines, clear_cart, get_or_create_cart, totals
from .catalog import accepting_orders, is_open_now
from .config import settings
from .db import Confirmation, Dish, Order, OrderEvent, Restaurant, User, utcnow
from .errors import ToolError
from .geo import eta_minutes
from .guardrails import blocked_reason

# The order simulator. Status is a function of how long ago the order was placed,
# so no background worker is needed and the behaviour is identical on every host.
TIMELINE: list[tuple[str, int]] = [
    ("PLACED", 0),
    ("ACCEPTED", 20),
    ("PREPARING", 60),
    ("OUT_FOR_DELIVERY", 120),
    ("DELIVERED", 300),
]
CANCELLABLE = {"PLACED", "ACCEPTED", "PREPARING"}


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _as_utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def status_for(order: Order, now: datetime | None = None) -> str:
    if order.status == "CANCELLED":
        return "CANCELLED"
    now = now or utcnow()
    elapsed = (now - _as_utc(order.placed_at)).total_seconds()
    current = TIMELINE[0][0]
    for status, after in TIMELINE:
        if elapsed >= after:
            current = status
    return current


def refresh_status(db: Session, order: Order) -> str:
    """Move the order forward if the clock says so, and record each transition."""
    new_status = status_for(order)
    if new_status != order.status:
        order.status = new_status
        db.add(OrderEvent(order_id=order.id, status=new_status))
        db.flush()
    return order.status


def order_payload(db: Session, order: Order) -> dict:
    status = refresh_status(db, order)
    events = list(db.scalars(select(OrderEvent).where(OrderEvent.order_id == order.id).order_by(OrderEvent.at)))
    timeline = [{"status": event.status, "at": event.at.isoformat()} for event in events]
    remaining = None
    if status not in ("DELIVERED", "CANCELLED"):
        elapsed = (utcnow() - _as_utc(order.placed_at)).total_seconds()
        remaining = max(0, int((order.eta_minutes * 60 - elapsed) // 60))
    return {
        "ok": True,
        "order_id": order.id,
        "status": status,
        "restaurant_id": order.restaurant_id,
        "restaurant_name": order.restaurant_name,
        "items": order.items,
        "subtotal": order.subtotal,
        "delivery_fee": order.delivery_fee,
        "total": order.total,
        "eta_minutes": order.eta_minutes,
        "minutes_remaining": remaining,
        "placed_at": _as_utc(order.placed_at).isoformat(),
        "address": json.loads(order.address_json or "{}"),
        "timeline": timeline,
        "cancellable": status in CANCELLABLE,
    }


def preview_order(db: Session, user: User, max_total: int | None = None) -> dict:
    cart = get_or_create_cart(db, user)
    lines = cart_lines(db, cart)
    if not lines:
        raise ToolError("EMPTY_CART", "The cart is empty, so there is nothing to preview.",
                        hint="Search for a restaurant and add a dish first.")
    restaurant = db.get(Restaurant, cart.restaurant_id)
    if restaurant is None or not accepting_orders(restaurant):
        raise ToolError("RESTAURANT_CLOSED", "That restaurant is closed right now, so this order cannot be placed.",
                        hint="Offer the user a restaurant that is open now.")

    profile = user.profile
    # Defence in depth: re-check every line against the profile at preview time.
    for line in lines:
        dish = db.get(Dish, line["dish_id"])
        reason = blocked_reason(profile.diet, profile.allergens, dish)
        if reason:
            raise ToolError("GUARDRAIL_BLOCKED",
                            f"{dish.name} no longer fits your profile ({reason}). Remove it before ordering.",
                            details={"dish_id": dish.id, "reason": reason})

    money = totals(lines)
    if max_total is not None and money["total"] > int(max_total):
        raise ToolError("BUDGET_EXCEEDED",
                        f"This cart comes to {money['total']} INR including delivery, over the "
                        f"{int(max_total)} INR the user set.",
                        hint="Remove a dish or pick cheaper ones until the total fits, then preview again.",
                        details={"total": money["total"], "max_total": int(max_total)})
    requires_second = money["total"] > settings.second_confirmation_threshold
    prep = max((db.get(Dish, line["dish_id"]).prep_minutes for line in lines), default=20)
    eta = eta_minutes(profile.lat, profile.lng, restaurant.lat, restaurant.lng, prep)

    token = secrets.token_urlsafe(24)
    expires = utcnow() + timedelta(minutes=settings.confirmation_ttl_minutes)
    db.add(Confirmation(
        user_id=user.id,
        token_hash=_hash_token(token),
        cart_hash=cart_hash(lines),
        total=money["total"],
        max_total=int(max_total) if max_total is not None else None,
        requires_second=requires_second,
        expires_at=expires,
    ))
    db.flush()

    warnings = []
    if not is_open_now(restaurant):
        warnings.append(f"{restaurant.name} is outside its stated hours ({restaurant.open_hours}); "
                        "the kitchen will start this order when it opens.")
    if profile.default_budget and money["total"] > profile.default_budget:
        warnings.append(f"This is {money['total']} INR, above your usual budget of {profile.default_budget} INR.")
    if requires_second:
        warnings.append(f"Orders above {settings.second_confirmation_threshold} INR need a second confirmation.")

    return {
        "ok": True,
        "confirmation_id": token,
        "restaurant_id": restaurant.id,
        "restaurant_name": restaurant.name,
        "items": lines,
        "subtotal": money["subtotal"],
        "delivery_fee": money["delivery_fee"],
        "total": money["total"],
        "currency": "INR",
        "eta_minutes": eta,
        "delivery_address": f"{profile.address_line}, {profile.city}".strip(", "),
        "requires_second_confirmation": requires_second,
        "max_total": int(max_total) if max_total is not None else None,
        "over_budget": bool(profile.default_budget and money["total"] > profile.default_budget),
        "default_budget": profile.default_budget,
        "warnings": warnings,
        "expires_at": expires.isoformat(),
        "next_step": ("Ask the user to confirm this exact cart and total. Only then call place_order "
                      "with this confirmation_id."),
    }


def place_order(db: Session, user: User, confirmation_id: str, confirm_above_2000: bool = False) -> dict:
    if not confirmation_id:
        raise ToolError("CONFIRMATION_REQUIRED",
                        "place_order needs the confirmation_id returned by preview_order.",
                        hint="Call preview_order, show the user the cart, and wait for their yes.")
    record = db.scalar(select(Confirmation).where(Confirmation.token_hash == _hash_token(confirmation_id)))
    if record is None or record.user_id != user.id:
        raise ToolError("CONFIRMATION_INVALID", "That confirmation id is not valid for this account.",
                        hint="Call preview_order again to get a fresh one.")
    if record.used_at is not None:
        raise ToolError("CONFIRMATION_USED", "That confirmation id has already been used.",
                        hint="Call preview_order again if the user wants to order again.")
    if _as_utc(record.expires_at) < utcnow():
        raise ToolError("CONFIRMATION_EXPIRED",
                        "That confirmation expired. Preview the cart again before ordering.",
                        hint="Call preview_order again.")

    cart = get_or_create_cart(db, user)
    lines = cart_lines(db, cart)
    if not lines:
        raise ToolError("EMPTY_CART", "The cart is empty, so there is nothing to order.")
    if cart_hash(lines) != record.cart_hash:
        raise ToolError("CART_CHANGED",
                        "The cart changed after it was previewed, so this confirmation no longer applies.",
                        hint="Call preview_order again and show the user the new total.")

    restaurant = db.get(Restaurant, cart.restaurant_id)
    if restaurant is None or not accepting_orders(restaurant):
        raise ToolError("RESTAURANT_CLOSED", "That restaurant closed before the order was placed.")

    money = totals(lines)
    if record.max_total is not None and money["total"] > record.max_total:
        raise ToolError("BUDGET_EXCEEDED",
                        f"This cart is {money['total']} INR, over the {record.max_total} INR cap it was "
                        f"previewed against.",
                        hint="Preview again with a cart that fits the budget.")
    if money["total"] != record.total:
        raise ToolError("TOTAL_CHANGED", "The total changed after preview. Preview again.")

    if record.requires_second and not confirm_above_2000:
        raise ToolError("NEED_SECOND_CONFIRMATION",
                        f"This order is {money['total']} INR, above the "
                        f"{settings.second_confirmation_threshold} INR limit for a single confirmation.",
                        hint="Tell the user the exact total and ask them to confirm again, then call "
                             "place_order with confirm_above_2000=true.",
                        details={"total": money["total"]})

    profile = user.profile
    prep = max((db.get(Dish, line["dish_id"]).prep_minutes for line in lines), default=20)
    eta = eta_minutes(profile.lat, profile.lng, restaurant.lat, restaurant.lng, prep)
    address = {"line": profile.address_line, "city": profile.city,
               "lat": profile.lat, "lng": profile.lng}

    order = Order(
        user_id=user.id,
        restaurant_id=restaurant.id,
        restaurant_name=restaurant.name,
        status="PLACED",
        items_json=json.dumps(lines),
        subtotal=money["subtotal"],
        delivery_fee=money["delivery_fee"],
        total=money["total"],
        eta_minutes=eta,
        address_json=json.dumps(address),
    )
    db.add(order)
    db.flush()
    db.add(OrderEvent(order_id=order.id, status="PLACED"))

    # Compare-and-set on the confirmation: two requests racing with the same id
    # must not both produce an order. Only the one that flips used_at from NULL wins.
    consumed = db.execute(
        update(Confirmation)
        .where(Confirmation.id == record.id, Confirmation.used_at.is_(None))
        .values(used_at=utcnow())
    )
    if consumed.rowcount != 1:
        raise ToolError("CONFIRMATION_USED", "That confirmation id has already been used.",
                        hint="Call preview_order again if the user wants to order again.")
    clear_cart(db, cart)
    db.flush()
    return order_payload(db, order)


def track_order(db: Session, user: User, order_id: str) -> dict:
    order = db.get(Order, order_id)
    if order is None or order.user_id != user.id:
        raise ToolError("ORDER_NOT_FOUND", f"No order {order_id} on this account.")
    return order_payload(db, order)


def cancel_order(db: Session, user: User, order_id: str) -> dict:
    order = db.get(Order, order_id)
    if order is None or order.user_id != user.id:
        raise ToolError("ORDER_NOT_FOUND", f"No order {order_id} on this account.")
    status = refresh_status(db, order)
    if status not in CANCELLABLE:
        raise ToolError("CANNOT_CANCEL",
                        f"The order is already {status.lower().replace('_', ' ')}, so it can no longer be cancelled.",
                        hint="Offer to help with something else instead.")
    order.status = "CANCELLED"
    order.cancelled_at = utcnow()
    db.add(OrderEvent(order_id=order.id, status="CANCELLED"))
    db.flush()
    return order_payload(db, order)


def recent_orders(db: Session, user: User, limit: int = 3) -> list[dict]:
    rows = list(db.scalars(
        select(Order).where(Order.user_id == user.id, Order.status != "CANCELLED")
        .order_by(Order.placed_at.desc()).limit(limit)
    ))
    return [{
        "order_id": row.id,
        "restaurant_name": row.restaurant_name,
        "items": row.items,
        "total": row.total,
        "placed_at": _as_utc(row.placed_at).isoformat(),
    } for row in rows]
