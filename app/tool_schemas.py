"""Typed output schemas for the MCP tools.

The MCP server publishes these as each tool's outputSchema, so a client knows the
shape of a result before calling it. Everything is optional (total=False) because a
refusal carries `ok: false` plus an `error` instead of the success fields.
"""
from __future__ import annotations

from typing import TypedDict


class ErrorOut(TypedDict, total=False):
    ok: bool
    error: dict


class SearchOut(ErrorOut, total=False):
    count: int
    city: str
    applied_filters: dict
    restaurants: list[dict]
    note: str


class MenuOut(ErrorOut, total=False):
    restaurant_id: str
    restaurant_name: str
    is_open: bool
    outside_stated_hours: bool
    open_hours: str
    description: str
    count: int
    dishes: list[dict]
    note: str


class CartOut(ErrorOut, total=False):
    cart_id: str
    restaurant_id: str | None
    restaurant_name: str | None
    items: list[dict]
    item_count: int
    subtotal: int
    delivery_fee: int
    total: int
    currency: str
    empty: bool
    replaced_restaurant: str
    note: str


class PreviewOut(ErrorOut, total=False):
    confirmation_id: str
    restaurant_id: str
    restaurant_name: str
    items: list[dict]
    subtotal: int
    delivery_fee: int
    total: int
    currency: str
    eta_minutes: int
    delivery_address: str
    requires_second_confirmation: bool
    max_total: int | None
    over_budget: bool
    default_budget: int
    warnings: list[str]
    expires_at: str
    next_step: str


class OrderOut(ErrorOut, total=False):
    order_id: str
    status: str
    restaurant_id: str
    restaurant_name: str
    items: list[dict]
    subtotal: int
    delivery_fee: int
    total: int
    eta_minutes: int
    minutes_remaining: int | None
    placed_at: str
    address: dict
    timeline: list[dict]
    cancellable: bool
