import uuid
from datetime import datetime

from pydantic import BaseModel, EmailStr


class UserCreate(BaseModel):
    email: EmailStr | None = None


class UserCreated(BaseModel):
    id: uuid.UUID
    email: str | None
    api_key: str
    created_at: datetime


class UserRead(BaseModel):
    id: uuid.UUID
    email: str | None
    created_at: datetime
