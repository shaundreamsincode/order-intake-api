from datetime import timedelta

from sqlmodel import Session, select

from app.auth import SESSION_COOKIE
from app.config import Settings, get_settings
from app.db import engine
from app.models import UserSession, utcnow
from tests.conftest import register, session_headers


def session_rows() -> list[UserSession]:
    with Session(engine) as db:
        return list(db.exec(select(UserSession)).all())


class TestCreateSession:
    def test_key_in_header_starts_a_session_and_returns_the_user(self, client, auth):
        me = client.get("/users/me", headers=auth).json()
        response = client.post("/auth/session", headers=auth)
        assert response.status_code == 200
        assert response.json() == me

    def test_key_in_json_body_starts_a_session(self, client, auth):
        response = client.post("/auth/session", json={"api_key": auth["X-API-Key"]})
        assert response.status_code == 200
        assert SESSION_COOKIE in response.cookies

    def test_cookie_is_httponly_secure_samesite_lax_for_24_hours(self, client, auth):
        cookie = client.post("/auth/session", headers=auth).headers["set-cookie"]
        attributes = {part.strip().lower() for part in cookie.split(";")}
        assert {"httponly", "secure", "samesite=lax", "max-age=86400", "path=/"} <= attributes

    def test_secure_defaults_on_and_can_be_turned_off_for_local_http(
        self, client, auth, monkeypatch
    ):
        assert Settings().session_cookie_secure is True
        monkeypatch.setattr(get_settings(), "session_cookie_secure", False)
        cookie = client.post("/auth/session", headers=auth).headers["set-cookie"]
        assert "secure" not in {part.strip().lower() for part in cookie.split(";")}

    def test_wrong_or_missing_key_gets_no_session(self, client, auth):
        for kwargs in (
            {"json": {"api_key": "oi_wrong"}},
            {"headers": {"X-API-Key": "oi_wrong"}},
            {},
        ):
            response = client.post("/auth/session", **kwargs)
            assert response.status_code == 401
            assert "set-cookie" not in response.headers
        assert session_rows() == []

    def test_only_a_hash_of_the_token_is_stored(self, client, auth):
        token = client.post("/auth/session", headers=auth).cookies[SESSION_COOKIE]
        (row,) = session_rows()
        assert row.token_hash != token
        assert token not in row.token_hash


class TestUseSession:
    def test_cookie_alone_authenticates(self, client, auth):
        me = client.get("/users/me", headers=auth).json()
        cookie = session_headers(client, auth)
        assert client.get("/users/me", headers=cookie).json() == me
        assert client.post("/orders", json={}, headers=cookie).status_code == 201

    def test_unknown_token_is_rejected(self, client):
        response = client.get("/users/me", headers={"Cookie": f"{SESSION_COOKIE}=not-a-session"})
        assert response.status_code == 401

    def test_expired_session_is_rejected_and_removed(self, client, auth):
        cookie = session_headers(client, auth)
        assert client.get("/users/me", headers=cookie).status_code == 200

        with Session(engine) as db:
            row = db.exec(select(UserSession)).one()
            row.expires_at = utcnow() - timedelta(seconds=1)
            db.add(row)
            db.commit()

        assert client.get("/users/me", headers=cookie).status_code == 401
        assert client.get("/orders", headers=cookie).status_code == 401
        assert session_rows() == []

    def test_a_bad_key_header_is_not_rescued_by_a_valid_cookie(self, client, auth):
        cookie = session_headers(client, auth)
        response = client.get("/users/me", headers={**cookie, "X-API-Key": "oi_wrong"})
        assert response.status_code == 401

    def test_sessions_belong_to_one_user(self, client):
        first = session_headers(client, register(client))
        second = session_headers(client, register(client))
        assert (
            client.get("/users/me", headers=first).json()["id"]
            != client.get("/users/me", headers=second).json()["id"]
        )


class TestLogout:
    def test_logout_deletes_the_session_and_clears_the_cookie(self, client, auth):
        cookie = session_headers(client, auth)
        response = client.post("/auth/logout", headers=cookie)
        assert response.status_code == 204
        assert f"{SESSION_COOKIE}=" in response.headers["set-cookie"]
        assert "max-age=0" in response.headers["set-cookie"].lower()
        assert session_rows() == []

        # The old cookie no longer works, and the API key still does.
        assert client.get("/users/me", headers=cookie).status_code == 401
        assert client.get("/users/me", headers=auth).status_code == 200

    def test_logout_without_a_session_is_harmless(self, client):
        assert client.post("/auth/logout").status_code == 204
