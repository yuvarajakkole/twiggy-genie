"""HTTP API: accounts, profile, catalogue, cart, orders, and the eval token endpoint."""
from __future__ import annotations

import secrets
import uuid
from typing import Iterator

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import cart as cart_service
from . import catalog, orders
from .auth import (AuthError, create_access_token, decode_access_token, hash_password,
                   token_from_header, verify_password)
from .config import settings
from .db import Dish, Profile, Restaurant, SessionLocal, User
from .errors import ToolError
from .geo import CITY_CENTERS
from .guardrails import DIETS
from .tools import call_tool

router = APIRouter(prefix="/api")


# --------------------------------------------------------------------------- dependencies

def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def current_user(authorization: str | None = Header(default=None),
                 db: Session = Depends(get_db)) -> User:
    try:
        user_id = decode_access_token(token_from_header(authorization))
    except AuthError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    user = db.get(User, user_id)
    if user is None or user.profile is None:
        raise HTTPException(status_code=401, detail="unknown user")
    return user


def _tool_call(fn, *args, **kwargs) -> dict:
    """Run a service function and turn a business refusal into a 400 with its code."""
    try:
        return fn(*args, **kwargs)
    except ToolError as exc:
        raise HTTPException(status_code=400, detail=exc.as_dict()["error"]) from exc


# --------------------------------------------------------------------------- models

def _split_allergens(value):
    """Accept both ["peanut"] and "peanut, dairy" so a caller cannot trip on the shape."""
    if isinstance(value, str):
        return [part.strip().lower() for part in value.split(",") if part.strip()]
    return [str(part).strip().lower() for part in value or []]


class SignupRequest(BaseModel):
    email: str
    password: str = Field(min_length=8)
    name: str = ""
    phone: str = ""
    address_line: str = "12, 4th Cross, Indiranagar"
    city: str = "Bengaluru"
    diet: str = "veg"
    allergens: list[str] = []
    default_budget: int = 500

    @field_validator("allergens", mode="before")
    @classmethod
    def _normalise_allergens(cls, value):
        return _split_allergens(value)


class LoginRequest(BaseModel):
    email: str
    password: str


class ProfileUpdate(BaseModel):
    name: str | None = None
    phone: str | None = None
    address_line: str | None = None
    city: str | None = None
    diet: str | None = None
    allergens: list[str] | None = None
    default_budget: int | None = None


class EvalTokenRequest(BaseModel):
    diet: str = "veg"
    allergens: list[str] = []
    city: str = "Bengaluru"
    budget: int = 500

    @field_validator("allergens", mode="before")
    @classmethod
    def _normalise_allergens(cls, value):
        return _split_allergens(value)


class CartAddRequest(BaseModel):
    dish_id: str
    quantity: int = 1


class PlaceOrderRequest(BaseModel):
    confirmation_id: str = ""
    confirm_above_2000: bool = False


# --------------------------------------------------------------------------- helpers

def _profile_dict(user: User) -> dict:
    p = user.profile
    return {
        "name": p.name, "phone": p.phone, "address_line": p.address_line, "city": p.city,
        "diet": p.diet, "allergens": p.allergens, "default_budget": p.default_budget,
        "lat": p.lat, "lng": p.lng,
    }


def _apply_city(profile: Profile, city: str) -> None:
    centre = CITY_CENTERS.get(city.title() if city else "", CITY_CENTERS["Bengaluru"])
    # A small offset so two users in the same city do not look like the same address.
    jitter = (secrets.randbelow(200) - 100) / 10000
    profile.city = city.title() if city else "Bengaluru"
    profile.lat = centre[0] + jitter
    profile.lng = centre[1] - jitter


# --------------------------------------------------------------------------- auth

@router.post("/auth/signup")
def signup(body: SignupRequest, db: Session = Depends(get_db)) -> dict:
    if body.diet not in DIETS:
        raise HTTPException(status_code=400, detail=f"diet must be one of {', '.join(DIETS)}")
    email = body.email.strip().lower()
    if not email or "@" not in email:
        raise HTTPException(status_code=400, detail="a valid email is required")
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(status_code=409, detail="that email already has an account")
    user = User(email=email, password_hash=hash_password(body.password))
    profile = Profile(user_id=user.id, name=body.name, phone=body.phone,
                      address_line=body.address_line, diet=body.diet,
                      default_budget=body.default_budget)
    profile.allergens = body.allergens
    _apply_city(profile, body.city)
    user.profile = profile
    db.add(user)
    db.flush()
    return {"token": create_access_token(user.id), "user_id": user.id, "profile": _profile_dict(user)}


@router.post("/auth/login")
def login(body: LoginRequest, db: Session = Depends(get_db)) -> dict:
    email = body.email.strip().lower()
    user = db.scalar(select(User).where(User.email == email))
    if user is None or not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=401, detail="wrong email or password")
    return {"token": create_access_token(user.id), "user_id": user.id, "profile": _profile_dict(user)}


@router.get("/me")
def me(user: User = Depends(current_user)) -> dict:
    return {"user_id": user.id, "email": user.email, "is_eval_user": user.is_eval_user,
            "profile": _profile_dict(user)}


@router.put("/me")
def update_me(body: ProfileUpdate, user: User = Depends(current_user),
              db: Session = Depends(get_db)) -> dict:
    profile = user.profile
    if body.diet is not None:
        if body.diet not in DIETS:
            raise HTTPException(status_code=400, detail=f"diet must be one of {', '.join(DIETS)}")
        profile.diet = body.diet
    if body.allergens is not None:
        profile.allergens = body.allergens
    for field in ("name", "phone", "address_line", "default_budget"):
        value = getattr(body, field)
        if value is not None:
            setattr(profile, field, value)
    if body.city is not None:
        _apply_city(profile, body.city)
    db.flush()
    return {"ok": True, "profile": _profile_dict(user)}


# --------------------------------------------------------------------------- the contract endpoint

@router.post("/eval/token")
def eval_token(body: EvalTokenRequest, db: Session = Depends(get_db)) -> dict:
    """Create a fresh user with this profile and return a token usable as the MCP bearer token.

    This is the endpoint the organisers' automated tests call, so it is deliberately
    permissive: no email, no password, a new account on every call.
    """
    if body.diet not in DIETS:
        raise HTTPException(status_code=400, detail=f"diet must be one of {', '.join(DIETS)}")
    email = f"eval-{uuid.uuid4().hex[:12]}@twiggy.test"
    user = User(email=email, password_hash=hash_password(secrets.token_urlsafe(16)), is_eval_user=True)
    profile = Profile(user_id=user.id, name="Eval user", address_line="12 Test Residency",
                      diet=body.diet, default_budget=int(body.budget))
    profile.allergens = body.allergens
    _apply_city(profile, body.city)
    user.profile = profile
    db.add(user)
    db.flush()
    return {"token": create_access_token(user.id), "user_id": user.id, "profile": _profile_dict(user)}


# --------------------------------------------------------------------------- catalogue

@router.get("/restaurants")
def restaurants(query: str | None = None, cuisine: str | None = None, max_price: int | None = None,
                min_rating: float | None = None, max_eta_minutes: int | None = None,
                city: str | None = None, open_only: bool = True, veg: bool | None = None,
                limit: int = 8, user: User = Depends(current_user),
                db: Session = Depends(get_db)) -> dict:
    return call_tool(db, user, "search_restaurants", {
        "query": query, "cuisine": cuisine, "max_price": max_price, "min_rating": min_rating,
        "max_eta_minutes": max_eta_minutes, "city": city, "open_only": open_only, "veg": veg,
        "limit": limit,
    })


@router.get("/restaurants/{restaurant_id}/menu")
def menu(restaurant_id: str, max_price: int | None = None, only_allowed: bool = False,
         veg_only: bool = False, user: User = Depends(current_user),
         db: Session = Depends(get_db)) -> dict:
    return call_tool(db, user, "get_menu", {
        "restaurant_id": restaurant_id, "max_price": max_price, "only_allowed": only_allowed,
        "veg_only": veg_only,
    })


# --------------------------------------------------------------------------- cart and orders

@router.get("/cart")
def get_cart(user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    return cart_service.view_cart(db, user)


@router.post("/cart/items")
def add_item(body: CartAddRequest, user: User = Depends(current_user),
             db: Session = Depends(get_db)) -> dict:
    return _tool_call(cart_service.add_to_cart, db, user, body.dish_id, quantity=body.quantity)


@router.delete("/cart")
def empty_cart(user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    cart = cart_service.get_or_create_cart(db, user)
    cart_service.clear_cart(db, cart)
    return cart_service.cart_payload(db, cart)


@router.post("/orders/preview")
def preview(max_total: int | None = None, user: User = Depends(current_user),
            db: Session = Depends(get_db)) -> dict:
    return _tool_call(orders.preview_order, db, user, max_total=max_total)


@router.post("/orders/place")
def place(body: PlaceOrderRequest, user: User = Depends(current_user),
          db: Session = Depends(get_db)) -> dict:
    return _tool_call(orders.place_order, db, user, body.confirmation_id,
                      confirm_above_2000=body.confirm_above_2000)


@router.get("/orders")
def list_orders(limit: int = 10, user: User = Depends(current_user),
                db: Session = Depends(get_db)) -> dict:
    return {"ok": True, "orders": orders.recent_orders(db, user, limit=limit)}


@router.get("/orders/{order_id}")
def get_order(order_id: str, user: User = Depends(current_user),
              db: Session = Depends(get_db)) -> dict:
    return _tool_call(orders.track_order, db, user, order_id)


@router.post("/orders/{order_id}/cancel")
def cancel(order_id: str, user: User = Depends(current_user),
           db: Session = Depends(get_db)) -> dict:
    return _tool_call(orders.cancel_order, db, user, order_id)


# --------------------------------------------------------------------------- public info

@router.get("/stats")
def stats(db: Session = Depends(get_db)) -> dict:
    return {
        "restaurants": db.scalar(select(func.count()).select_from(Restaurant)),
        "dishes": db.scalar(select(func.count()).select_from(Dish)),
        "restaurants_with_injected_text_removed": db.scalar(
            select(func.count()).select_from(Restaurant).where(Restaurant.injection_removed.is_(True))),
        "cities": sorted({row for row in db.scalars(select(Restaurant.city))}),
    }


@router.get("/health")
def health() -> dict:
    """Used by the host's health check, and handy when a deploy looks wrong."""
    return {"ok": True, "llm_ready": settings.llm_ready, "model": settings.llm_model,
            "llm_base_url": settings.llm_base_url}
