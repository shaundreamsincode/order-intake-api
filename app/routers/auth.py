from fastapi import APIRouter, Depends, HTTPException, Response, Security, status
from sqlmodel import Session

from app.auth import (
    SESSION_COOKIE,
    api_key_header,
    end_session,
    session_cookie,
    start_session,
    user_for_api_key,
)
from app.config import Settings, get_settings
from app.db import get_session
from app.models import User
from app.schemas import SessionCreate, UserRead

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/session", response_model=UserRead)
def create_session(
    response: Response,
    payload: SessionCreate | None = None,
    header_key: str | None = Security(api_key_header),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> User:
    """Exchange an API key for a 24-hour session cookie.

    The key may be sent in the `X-API-Key` header or as `{"api_key": ...}`.
    """
    api_key = header_key or (payload.api_key if payload else None)
    user = user_for_api_key(session, api_key) if api_key else None
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing or invalid API key"
        )
    token = start_session(session, user, settings.session_hours)
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=settings.session_hours * 3600,
        path="/",
        httponly=True,  # page scripts cannot read it
        secure=settings.session_cookie_secure,  # HTTPS only, unless turned off for local use
        samesite="lax",  # not sent on cross-site POST, PATCH or DELETE
    )
    return user


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    response: Response,
    token: str | None = Security(session_cookie),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> None:
    """End the session and clear the cookie. Safe to call when not signed in."""
    if token:
        end_session(session, token)
    response.delete_cookie(
        SESSION_COOKIE,
        path="/",
        httponly=True,
        secure=settings.session_cookie_secure,
        samesite="lax",
    )
