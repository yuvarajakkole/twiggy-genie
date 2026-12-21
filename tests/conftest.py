"""Shared fixtures. Environment is set before the app is imported."""
import os
import pathlib

DB_PATH = "/tmp/twiggy-pytest.db"
if os.path.exists(DB_PATH):
    os.remove(DB_PATH)

os.environ["SECRET_KEY"] = "test-secret-key-for-pytest-only-1234567890"
os.environ["DATABASE_URL"] = f"sqlite:///{DB_PATH}"
os.environ["LLM_API_KEY"] = ""
os.environ["DELIVERY_FEE"] = "29"
os.environ["FREE_DELIVERY_ABOVE"] = "499"
os.environ["SECOND_CONFIRMATION_THRESHOLD"] = "2000"

import pytest                      # noqa: E402
from fastapi.testclient import TestClient   # noqa: E402

from app.main import app           # noqa: E402


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def user(client):
    """A fresh veg user who is allergic to peanuts."""
    response = client.post("/api/eval/token", json={
        "diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 400,
    })
    assert response.status_code == 200, response.text
    body = response.json()
    return {"token": body["token"], "headers": {"Authorization": f"Bearer {body['token']}"},
            "user_id": body["user_id"]}
