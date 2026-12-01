import hashlib
import secrets

from fastapi import Depends, HTTPException, Security, status
from fastapi.security import APIKeyHeader
from sqlmodel import Session, select

from app.db import get_session
from app.models import User

api_key_header = APIKeyHeader(
    name="X-API-Key",
    auto_error=False,
    description="The key returned once by POST /users.",
)


def generate_api_key() -> str:
    return "oi_" + secrets.token_urlsafe(32)


def hash_api_key(api_key: str) -> str:
    # The key is 32 random bytes, so a fast unsalted hash is enough: there is
    # nothing to brute-force, unlike a human-chosen password.
    return hashlib.sha256(api_key.encode()).hexdigest()


def get_current_user(
    api_key: str | None = Security(api_key_header),
    session: Session = Depends(get_session),
) -> User:
    if api_key:
        user = session.exec(
            select(User).where(User.api_key_hash == hash_api_key(api_key))
        ).first()
        if user:
            return user
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Missing or invalid API key",
    )
