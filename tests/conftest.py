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


def session_headers(client: TestClient, api_key_headers: dict[str, str]) -> dict[str, str]:
    """Exchange a key for a session and return headers carrying only the cookie."""
    from app.auth import SESSION_COOKIE

    response = client.post("/auth/session", headers=api_key_headers)
    assert response.status_code == 200, response.text
    token = response.cookies[SESSION_COOKIE]
    # Keep the client's cookie jar empty so each request sends exactly what the test passes.
    client.cookies.clear()
    return {"Cookie": f"{SESSION_COOKIE}={token}"}


@pytest.fixture(params=["header", "cookie"])
def new_user(request, client):
    """A function that creates a user and returns their auth headers.

    Tests that use it run twice: once authenticating with X-API-Key and once
    with the session cookie.
    """

    def create() -> dict[str, str]:
        headers = register(client)
        return headers if request.param == "header" else session_headers(client, headers)

    return create
