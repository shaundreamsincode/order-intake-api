from app.config import Settings
from tests.conftest import register


def test_health_needs_no_auth(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_register_returns_a_key_that_authenticates(client):
    response = client.post("/users", json={"email": "a@example.com"})
    assert response.status_code == 201
    body = response.json()
    assert body["api_key"].startswith("oi_")

    me = client.get("/users/me", headers={"X-API-Key": body["api_key"]})
    assert me.status_code == 200
    assert me.json()["id"] == body["id"]
    assert "api_key" not in me.json()


def test_register_without_a_body(client):
    assert client.post("/users").status_code == 201


def test_same_email_twice_gives_two_independent_users(client):
    first = client.post("/users", json={"email": "a@example.com"}).json()
    second = client.post("/users", json={"email": "a@example.com"}).json()
    assert first["id"] != second["id"]
    assert first["api_key"] != second["api_key"]


def test_missing_key_is_rejected(client):
    assert client.get("/users/me").status_code == 401


def test_wrong_key_is_rejected(client):
    register(client)
    assert client.get("/users/me", headers={"X-API-Key": "oi_wrong"}).status_code == 401


def test_postgres_urls_are_pointed_at_psycopg3():
    for given in ("postgres://u:p@host/db", "postgresql://u:p@host/db"):
        assert Settings(database_url=given).sqlalchemy_url == "postgresql+psycopg://u:p@host/db"
    assert Settings(database_url="sqlite://").sqlalchemy_url == "sqlite://"


def test_review_page_is_served_at_the_root(client):
    response = client.get("/")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert "Order Intake Review" in response.text
