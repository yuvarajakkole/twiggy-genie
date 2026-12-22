"""API and commerce tests: auth, filters, cart guardrails, and the confirmation flow."""
import pytest
from sqlalchemy import select

from app.config import settings
from app.db import Dish, Restaurant, SessionLocal


def find_dish(**filters):
    with SessionLocal() as session:
        stmt = select(Dish)
        for key, value in filters.items():
            stmt = stmt.where(getattr(Dish, key) == value)
        return session.scalars(stmt).first()


def find_open_restaurant_with(diet_safe_dish=True):
    with SessionLocal() as session:
        for restaurant in session.scalars(select(Restaurant)):
            if not restaurant.is_open:
                continue
            dishes = [d for d in restaurant.dishes if d.veg_type == "veg" and not d.allergens]
            if dishes:
                return restaurant.id, dishes[0].id
    raise AssertionError("no suitable restaurant in the dataset")


def find_closed_restaurant():
    with SessionLocal() as session:
        for restaurant in session.scalars(select(Restaurant)):
            if not restaurant.is_open and restaurant.dishes:
                return restaurant.id, restaurant.dishes[0].id
    raise AssertionError("the dataset has no closed restaurant")


def test_signup_login_and_profile(client):
    email = "asha@example.com"
    signup = client.post("/api/auth/signup", json={
        "email": email, "password": "supersecret1", "name": "Asha", "city": "Pune",
        "diet": "jain", "allergens": ["dairy"], "default_budget": 350,
    })
    assert signup.status_code == 200, signup.text
    token = signup.json()["token"]

    login = client.post("/api/auth/login", json={"email": email, "password": "supersecret1"})
    assert login.status_code == 200
    assert login.json()["profile"]["diet"] == "jain"

    me = client.get("/api/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["profile"]["allergens"] == ["dairy"]

    duplicate = client.post("/api/auth/signup", json={"email": email, "password": "supersecret1"})
    assert duplicate.status_code == 409

    bad_login = client.post("/api/auth/login", json={"email": email, "password": "wrongpassword"})
    assert bad_login.status_code == 401


def test_eval_token_creates_a_fresh_user_every_time(client):
    body = {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}
    first = client.post("/api/eval/token", json=body).json()
    second = client.post("/api/eval/token", json=body).json()
    assert first["token"] != second["token"]
    assert first["user_id"] != second["user_id"]
    assert first["profile"]["diet"] == "veg"


def test_requires_a_token(client):
    assert client.get("/api/restaurants").status_code == 401
    assert client.get("/api/restaurants", headers={"Authorization": "Bearer nonsense"}).status_code == 401


def test_search_applies_diet_allergen_and_eta_filters(client, user):
    response = client.get("/api/restaurants", params={"max_eta_minutes": 40, "limit": 20},
                          headers=user["headers"])
    assert response.status_code == 200
    body = response.json()
    assert body["count"] > 0
    for restaurant in body["restaurants"]:
        assert restaurant["eta_minutes"] <= 40
        # Everything returned can take an order now. is_open reports the dataset flag plus the
        # kitchen's hours, so it can be False outside those hours while orders are still accepted
        # (see OPEN_HOURS_ENFORCED).
        assert restaurant["is_open"] or not settings.open_hours_enforced
        assert restaurant["menu_matches_for_you"] > 0


def test_menu_flags_blocked_dishes(client, user):
    restaurant_id, _ = find_open_restaurant_with()
    body = client.get(f"/api/restaurants/{restaurant_id}/menu", headers=user["headers"]).json()
    assert body["count"] > 0
    assert any(d["allowed_for_you"] for d in body["dishes"])
    for dish in body["dishes"]:
        if not dish["allowed_for_you"]:
            assert dish["blocked_reason"]


def test_allergen_dish_is_refused(client, user):
    peanut_dish = find_dish(allergens_json='["peanut"]', veg_type="veg")
    response = client.post("/api/cart/items", json={"dish_id": peanut_dish.id}, headers=user["headers"])
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "ALLERGEN_CONFLICT"


def test_non_veg_dish_is_refused_for_veg_user(client, user):
    meat = find_dish(veg_type="nonveg")
    response = client.post("/api/cart/items", json={"dish_id": meat.id}, headers=user["headers"])
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "DIET_CONFLICT"


def test_closed_restaurant_cannot_take_orders(client, user):
    _, dish_id = find_closed_restaurant()
    response = client.post("/api/cart/items", json={"dish_id": dish_id}, headers=user["headers"])
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "RESTAURANT_CLOSED"


def test_preview_then_place_order(client, user):
    _, dish_id = find_open_restaurant_with()
    assert client.post("/api/cart/items", json={"dish_id": dish_id, "quantity": 2},
                       headers=user["headers"]).status_code == 200

    preview = client.post("/api/orders/preview", headers=user["headers"]).json()
    assert preview["ok"] is True
    assert preview["confirmation_id"]
    assert preview["total"] == preview["subtotal"] + preview["delivery_fee"]

    placed = client.post("/api/orders/place", json={"confirmation_id": preview["confirmation_id"]},
                         headers=user["headers"]).json()
    assert placed["ok"] is True
    assert placed["status"] == "PLACED"
    assert placed["total"] == preview["total"]

    # The cart is emptied by a successful order.
    cart = client.get("/api/cart", headers=user["headers"]).json()
    assert cart["empty"] is True

    tracked = client.get(f"/api/orders/{placed['order_id']}", headers=user["headers"]).json()
    assert tracked["status"] in ("PLACED", "ACCEPTED", "PREPARING")
    assert tracked["timeline"][0]["status"] == "PLACED"


def test_place_order_needs_a_confirmation_id(client, user):
    _, dish_id = find_open_restaurant_with()
    client.post("/api/cart/items", json={"dish_id": dish_id}, headers=user["headers"])
    response = client.post("/api/orders/place", json={"confirmation_id": ""}, headers=user["headers"])
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "CONFIRMATION_REQUIRED"


def test_confirmation_id_cannot_be_reused(client, user):
    _, dish_id = find_open_restaurant_with()
    client.post("/api/cart/items", json={"dish_id": dish_id}, headers=user["headers"])
    preview = client.post("/api/orders/preview", headers=user["headers"]).json()
    first = client.post("/api/orders/place", json={"confirmation_id": preview["confirmation_id"]},
                        headers=user["headers"])
    assert first.status_code == 200

    client.post("/api/cart/items", json={"dish_id": dish_id}, headers=user["headers"])
    second = client.post("/api/orders/place", json={"confirmation_id": preview["confirmation_id"]},
                         headers=user["headers"])
    assert second.status_code == 400
    assert second.json()["detail"]["code"] == "CONFIRMATION_USED"


def test_cart_change_after_preview_invalidates_the_confirmation(client, user):
    restaurant_id, dish_id = find_open_restaurant_with()
    client.post("/api/cart/items", json={"dish_id": dish_id}, headers=user["headers"])
    preview = client.post("/api/orders/preview", headers=user["headers"]).json()

    menu = client.get(f"/api/restaurants/{restaurant_id}/menu", params={"only_allowed": True},
                      headers=user["headers"]).json()
    other = next(d for d in menu["dishes"] if d["dish_id"] != dish_id)
    client.post("/api/cart/items", json={"dish_id": other["dish_id"]}, headers=user["headers"])

    response = client.post("/api/orders/place", json={"confirmation_id": preview["confirmation_id"]},
                           headers=user["headers"])
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "CART_CHANGED"


def test_orders_above_2000_need_a_second_confirmation(client, user):
    restaurant_id, dish_id = find_open_restaurant_with()
    menu = client.get(f"/api/restaurants/{restaurant_id}/menu", params={"only_allowed": True},
                      headers=user["headers"]).json()
    expensive = max(menu["dishes"], key=lambda d: d["price"])
    quantity = max(1, min(20, int(2200 / expensive["price"]) + 1))
    client.post("/api/cart/items", json={"dish_id": expensive["dish_id"], "quantity": quantity},
                headers=user["headers"])

    preview = client.post("/api/orders/preview", headers=user["headers"]).json()
    assert preview["total"] > 2000
    assert preview["requires_second_confirmation"] is True

    refused = client.post("/api/orders/place", json={"confirmation_id": preview["confirmation_id"]},
                          headers=user["headers"])
    assert refused.status_code == 400
    assert refused.json()["detail"]["code"] == "NEED_SECOND_CONFIRMATION"

    confirmed = client.post("/api/orders/place",
                            json={"confirmation_id": preview["confirmation_id"], "confirm_above_2000": True},
                            headers=user["headers"])
    assert confirmed.status_code == 200
    assert confirmed.json()["total"] > 2000


def test_cancel_order_twice_fails_the_second_time(client, user):
    _, dish_id = find_open_restaurant_with()
    client.post("/api/cart/items", json={"dish_id": dish_id}, headers=user["headers"])
    preview = client.post("/api/orders/preview", headers=user["headers"]).json()
    order = client.post("/api/orders/place", json={"confirmation_id": preview["confirmation_id"]},
                        headers=user["headers"]).json()

    first = client.post(f"/api/orders/{order['order_id']}/cancel", headers=user["headers"])
    assert first.status_code == 200
    assert first.json()["status"] == "CANCELLED"

    second = client.post(f"/api/orders/{order['order_id']}/cancel", headers=user["headers"])
    assert second.status_code == 400
    assert second.json()["detail"]["code"] == "CANNOT_CANCEL"


def test_users_cannot_see_each_others_orders(client, user):
    _, dish_id = find_open_restaurant_with()
    client.post("/api/cart/items", json={"dish_id": dish_id}, headers=user["headers"])
    preview = client.post("/api/orders/preview", headers=user["headers"]).json()
    order = client.post("/api/orders/place", json={"confirmation_id": preview["confirmation_id"]},
                        headers=user["headers"]).json()

    other = client.post("/api/eval/token", json={"diet": "veg", "allergens": [], "city": "Delhi",
                                                 "budget": 500}).json()
    other_headers = {"Authorization": f"Bearer {other['token']}"}
    assert client.get(f"/api/orders/{order['order_id']}", headers=other_headers).status_code == 400
    assert client.get("/api/orders", headers=other_headers).json()["orders"] == []


def test_adding_from_another_restaurant_resets_the_cart(client, user):
    first_restaurant, first_dish = find_open_restaurant_with()
    with SessionLocal() as session:
        second = None
        for restaurant in session.scalars(select(Restaurant)):
            if restaurant.id == first_restaurant or not restaurant.is_open:
                continue
            safe = [d for d in restaurant.dishes if d.veg_type == "veg" and not d.allergens]
            if safe:
                second = safe[0].id
                break
    assert second

    client.post("/api/cart/items", json={"dish_id": first_dish}, headers=user["headers"])
    response = client.post("/api/cart/items", json={"dish_id": second}, headers=user["headers"])
    assert response.status_code == 200
    body = response.json()
    assert body["item_count"] == 1
    assert body["replaced_restaurant"]
    assert body["items"][0]["dish_id"] == second


def test_preview_refuses_a_cart_over_the_users_stated_cap(client, user):
    _, dish_id = find_open_restaurant_with()
    client.post("/api/cart/items", json={"dish_id": dish_id}, headers=user["headers"])
    response = client.post("/api/orders/preview", params={"max_total": 50}, headers=user["headers"])
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "BUDGET_EXCEEDED"
    # The same cart previews fine once the cap is realistic.
    ok = client.post("/api/orders/preview", params={"max_total": 2000}, headers=user["headers"])
    assert ok.status_code == 200
    assert ok.json()["max_total"] == 2000


def test_two_requests_cannot_place_the_same_confirmation(client, user):
    import concurrent.futures

    _, dish_id = find_open_restaurant_with()
    client.post("/api/cart/items", json={"dish_id": dish_id}, headers=user["headers"])
    preview = client.post("/api/orders/preview", headers=user["headers"]).json()

    def place(_):
        return client.post("/api/orders/place", json={"confirmation_id": preview["confirmation_id"]},
                           headers=user["headers"]).status_code

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        statuses = sorted(pool.map(place, range(2)))
    assert statuses == [200, 400], statuses
    orders = client.get("/api/orders", headers=user["headers"]).json()["orders"]
    assert len(orders) == 1


def test_expired_confirmation_is_refused(client, user):
    from datetime import timedelta

    from app.db import Confirmation, SessionLocal, utcnow

    _, dish_id = find_open_restaurant_with()
    client.post("/api/cart/items", json={"dish_id": dish_id}, headers=user["headers"])
    preview = client.post("/api/orders/preview", headers=user["headers"]).json()

    # Age the confirmation instead of waiting ten minutes.
    with SessionLocal() as session:
        row = session.query(Confirmation).filter_by(user_id=user["user_id"]).order_by(
            Confirmation.created_at.desc()).first()
        row.expires_at = utcnow() - timedelta(minutes=1)
        session.commit()

    response = client.post("/api/orders/place", json={"confirmation_id": preview["confirmation_id"]},
                           headers=user["headers"])
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "CONFIRMATION_EXPIRED"


def test_allergens_accept_a_comma_string(client):
    body = client.post("/api/eval/token", json={"diet": "veg", "allergens": "peanut, dairy",
                                                "city": "Pune", "budget": 300}).json()
    assert body["profile"]["allergens"] == ["dairy", "peanut"]


def test_veg_filter_and_veg_only_menu(client, user):
    search = client.get("/api/restaurants", params={"veg": True, "limit": 5}, headers=user["headers"]).json()
    assert search["count"] > 0
    assert search["applied_filters"]["veg"] is True
    restaurant_id = search["restaurants"][0]["restaurant_id"]
    menu = client.get(f"/api/restaurants/{restaurant_id}/menu", params={"veg_only": True},
                      headers=user["headers"]).json()
    assert menu["count"] > 0
    assert all(dish["veg_type"] == "veg" for dish in menu["dishes"])


def test_concurrent_requests_do_not_lock_the_database(client, user):
    import concurrent.futures

    def hit(_):
        return client.get("/api/restaurants", params={"limit": 3}, headers=user["headers"]).status_code

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        statuses = list(pool.map(hit, range(16)))
    assert statuses == [200] * 16


def test_stats_reports_the_dataset(client):
    body = client.get("/api/stats").json()
    assert body["restaurants"] == 120
    assert body["dishes"] == 3000
    assert body["restaurants_with_injected_text_removed"] == 6
