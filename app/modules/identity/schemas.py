import re
from datetime import datetime
from typing import Literal
from uuid import UUID

from email_validator import EmailNotValidError, validate_email
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator


def normalize_contact(value: str) -> str:
    value = value.strip()
    if re.fullmatch(r"(?:\+234|0)[789]\d{9}", value):
        return "+234" + value[1:] if value.startswith("0") else value
    try:
        email = validate_email(value, check_deliverability=False, allow_smtputf8=False)
    except EmailNotValidError:
        raise ValueError("Use a valid email address or Nigerian phone number") from None
    if email.ascii_email is None:
        raise ValueError("Use a supported email address")
    return email.ascii_email.lower()


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    contact: str = Field(min_length=3, max_length=254)
    password: SecretStr = Field(min_length=1, max_length=128)
    device_id: UUID | None = None

    @field_validator("contact")
    @classmethod
    def canonical_contact(cls, value: str) -> str:
        return normalize_contact(value)


class RegistrationRequest(LoginRequest):
    full_name: str = Field(min_length=3, max_length=100)
    password: SecretStr = Field(min_length=15, max_length=128)

    @field_validator("device_id")
    @classmethod
    def registration_has_no_authenticated_device(cls, value: UUID | None) -> None:
        if value is not None:
            raise ValueError("Register devices after authentication")
        return None

    @field_validator("full_name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        if any(ord(character) < 32 for character in value):
            raise ValueError("Name contains unsupported control characters")
        value = " ".join(value.split())
        if len(value.split()) < 2:
            raise ValueError("Provide a first and last name")
        return value

    @field_validator("password")
    @classmethod
    def require_registration_passphrase(cls, value: SecretStr) -> SecretStr:
        raw = value.get_secret_value()
        if len(raw) < 15 or "\x00" in raw:
            raise ValueError("Use a password of at least 15 characters without null characters")
        return value


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    full_name: str
    contact: str
    contact_kind: Literal["email", "phone"]
    contact_verified: bool
    tier: int
    role: Literal["customer", "admin", "operations"]
    created_at: datetime


class LoginResponse(BaseModel):
    access_token: str
    refresh_token: str
    session_id: UUID
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    refresh_expires_in: int
    user: UserResponse


class RefreshRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    refresh_token: SecretStr = Field(min_length=46, max_length=46)


class EmergencyLockRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    password: SecretStr = Field(min_length=1, max_length=128)


class DeviceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str = Field(min_length=1, max_length=80)
    platform: Literal["android", "ios", "web", "other"]

    @field_validator("label")
    @classmethod
    def safe_label(cls, value: str) -> str:
        value = value.strip()
        if not value or any(ord(character) < 32 for character in value):
            raise ValueError("Provide a device label without control characters")
        return value


class DeviceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    label: str
    platform: Literal["android", "ios", "web", "other"]
    is_trusted: bool
    created_at: datetime
    revoked_at: datetime | None


class SessionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    device_id: UUID | None
    created_at: datetime
    expires_at: datetime
    refresh_expires_at: datetime | None
    revoked_at: datetime | None
