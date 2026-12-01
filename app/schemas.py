import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field

FieldText = Field(default=None, max_length=200)


class OrderFields(BaseModel):
    """The five order fields as a person submits them. All are optional."""

    model_config = ConfigDict(extra="forbid")

    patient_first_name: str | None = FieldText
    patient_last_name: str | None = FieldText
    patient_dob: str | None = Field(
        default=None,
        max_length=200,
        description="Month/day/year or ISO. Kept as written if it is not a real date.",
        examples=["12/05/1960"],
    )
    provider_name: str | None = FieldText
    provider_npi: str | None = FieldText


class OrderCreate(OrderFields):
    pass


class OrderUpdate(OrderFields):
    status: Literal["reviewed"] | None = Field(
        default=None,
        description="Set to `reviewed` to confirm the values after checking them by hand.",
    )


class FieldDetail(BaseModel):
    issues: list[str] = []
    evidence_quote: str | None = None
    page: int | None = None
    source: str
    legibility: str | None = None
    other_values_seen: list[str] = []


class OrderRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    status: str
    patient_first_name: str | None
    patient_last_name: str | None
    patient_dob: date | None
    patient_dob_raw: str | None
    provider_name: str | None
    provider_npi: str | None
    field_details: dict[str, FieldDetail]
    document_issues: list[str]
    source_filename: str | None
    created_at: datetime
    updated_at: datetime


class UserCreate(BaseModel):
    email: EmailStr | None = None


class SessionCreate(BaseModel):
    api_key: str | None = Field(default=None, max_length=200)


class UserCreated(BaseModel):
    id: uuid.UUID
    email: str | None
    api_key: str
    created_at: datetime


class UserRead(BaseModel):
    id: uuid.UUID
    email: str | None
    created_at: datetime
