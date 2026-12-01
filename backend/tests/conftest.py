import os

# Must be set before the app is imported: the engine is built at import time.
os.environ["DATABASE_URL"] = "sqlite://"
os.environ.setdefault("ANTHROPIC_API_KEY", "test-key-not-real")

import pytest
from fastapi.testclient import TestClient
from sqlmodel import SQLModel

from app.db import engine
from app.main import app


@pytest.fixture
def client():
    SQLModel.metadata.drop_all(engine)
    with TestClient(app) as test_client:
        yield test_client


def register(client: TestClient, email: str | None = None) -> dict[str, str]:
    """Create a user and return the auth headers for them."""
    body = {"email": email} if email else None
    response = client.post("/users", json=body)
    assert response.status_code == 201, response.text
    return {"X-API-Key": response.json()["api_key"]}


@pytest.fixture
def auth(client):
    return register(client)
