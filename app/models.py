import uuid
from datetime import UTC, date, datetime

from sqlalchemy import JSON, Column
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(UTC)


class User(SQLModel, table=True):
    __tablename__ = "users"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    email: str | None = None
    api_key_hash: str = Field(unique=True, index=True)
    created_at: datetime = Field(default_factory=utcnow)


class UserSession(SQLModel, table=True):
    """A browser session for the review page. API clients use the key directly."""

    __tablename__ = "sessions"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    user_id: uuid.UUID = Field(foreign_key="users.id", index=True)
    token_hash: str = Field(unique=True, index=True)
    expires_at: datetime
    created_at: datetime = Field(default_factory=utcnow)


class Order(SQLModel, table=True):
    __tablename__ = "orders"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    user_id: uuid.UUID = Field(foreign_key="users.id", index=True)
    status: str = Field(default="needs_review")

    patient_first_name: str | None = None
    patient_last_name: str | None = None
    # Set only when the date read from the document is a real calendar date.
    patient_dob: date | None = None
    # Always the text as read, so a failing value is kept for a human to correct.
    patient_dob_raw: str | None = None
    provider_name: str | None = None
    provider_npi: str | None = None

    # Per field: issues, evidence_quote, page, source, legibility, other_values_seen.
    field_details: dict = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    document_issues: list = Field(default_factory=list, sa_column=Column(JSON, nullable=False))

    source_filename: str | None = None
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)
