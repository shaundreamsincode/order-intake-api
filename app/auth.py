"""Two ways to authenticate, resolving to the same user.

- API clients send the key in an `X-API-Key` header on every request.
- The review page exchanges the key once for a session cookie, so the key does
  not have to live in the browser.
"""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from fastapi import Depends, HTTPException, Security, status
from fastapi.security import APIKeyCookie, APIKeyHeader
from sqlmodel import Session, select

from app.db import get_session
from app.models import User, UserSession, utcnow

SESSION_COOKIE = "oi_session"

api_key_header = APIKeyHeader(
    name="X-API-Key",
    auto_error=False,
    description="The key returned once by POST /users.",
)
session_cookie = APIKeyCookie(
    name=SESSION_COOKIE,
    auto_error=False,
    description="Set by POST /auth/session. Used by the review page.",
)


def _sha256(secret: str) -> str:
    # Keys and session tokens are 32 random bytes, so a fast unsalted hash is
    # enough: there is nothing to brute-force, unlike a human-chosen password.
    return hashlib.sha256(secret.encode()).hexdigest()


def generate_api_key() -> str:
    return "oi_" + secrets.token_urlsafe(32)


def hash_api_key(api_key: str) -> str:
    return _sha256(api_key)


def user_for_api_key(session: Session, api_key: str) -> User | None:
    return session.exec(select(User).where(User.api_key_hash == hash_api_key(api_key))).first()


def _as_utc(moment: datetime) -> datetime:
    # SQLite hands datetimes back without a timezone; they were stored as UTC.
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def start_session(session: Session, user: User, hours: int) -> str:
    """Create a session row and return the token to put in the cookie.

    Only the hash is stored, so a copy of the database cannot be used to sign in.
    """
    token = secrets.token_urlsafe(32)
    session.add(
        UserSession(
            user_id=user.id,
            token_hash=_sha256(token),
            expires_at=utcnow() + timedelta(hours=hours),
        )
    )
    session.commit()
    return token


def end_session(session: Session, token: str) -> None:
    row = session.exec(select(UserSession).where(UserSession.token_hash == _sha256(token))).first()
    if row:
        session.delete(row)
        session.commit()


def user_for_session_token(session: Session, token: str) -> User | None:
    row = session.exec(select(UserSession).where(UserSession.token_hash == _sha256(token))).first()
    if row is None:
        return None
    if _as_utc(row.expires_at) <= utcnow():
        session.delete(row)
        session.commit()
        return None
    return session.get(User, row.user_id)


def get_current_user(
    api_key: str | None = Security(api_key_header),
    token: str | None = Security(session_cookie),
    session: Session = Depends(get_session),
) -> User:
    user = None
    if api_key:
        # A header that is present must be valid. A bad key is never rescued
        # by a cookie that happens to be on the same request.
        user = user_for_api_key(session, api_key)
    elif token:
        user = user_for_session_token(session, token)
    if user:
        return user
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Missing or invalid API key",
    )
