from fastapi import APIRouter, Depends, status
from sqlmodel import Session

from app.auth import generate_api_key, get_current_user, hash_api_key
from app.db import get_session
from app.models import User
from app.schemas import UserCreated, UserRead

router = APIRouter(prefix="/users", tags=["users"])


@router.post("", response_model=UserCreated, status_code=status.HTTP_201_CREATED)
def create_user(session: Session = Depends(get_session)) -> UserCreated:
    """Create a user and return their API key. The key is shown only this once.

    No details are asked for: a user is just the owner of a key and its orders.
    """
    api_key = generate_api_key()
    user = User(api_key_hash=hash_api_key(api_key))
    session.add(user)
    session.commit()
    session.refresh(user)
    return UserCreated(id=user.id, api_key=api_key, created_at=user.created_at)


@router.get("/me", response_model=UserRead)
def read_me(user: User = Depends(get_current_user)) -> User:
    return user
