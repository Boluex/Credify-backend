import re
from datetime import datetime, time
from decimal import Decimal
from typing import Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator

from app.core.tier_policy import ngn_amount


class ChallengeIssueRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    password: SecretStr = Field(min_length=1, max_length=128)


class ChallengeConfirmRequest(ChallengeIssueRequest):
    beneficiary_id: UUID
    amount: str = Field(min_length=1, max_length=20)
    currency: str = Field(pattern="^NGN$")


class RuleSignalResponse(BaseModel):
    control: str
    status: str
    reason: str


class ChallengeResponse(BaseModel):
    id: UUID
    workflow_id: UUID
    status: str
    decision: str
    expires_at: datetime
    signals: list[RuleSignalResponse]
    authorization_complete: bool = False


class ShieldControls(BaseModel):
    night_guard_enabled: bool
    large_transaction_enabled: bool
    double_check_enabled: bool
    location_guard_enabled: bool
    scam_alert_enabled: bool
    adaptive_enabled: bool


class ShieldSettingsResponse(ShieldControls):
    model_config = ConfigDict(from_attributes=True)

    updated_at: datetime | None = None
    night_start_local: time | None = None
    night_end_local: time | None = None
    large_threshold_ngn: Decimal | None = None


class ShieldSettingsUpdate(ShieldControls):
    model_config = ConfigDict(extra="forbid")

    password: SecretStr = Field(min_length=1, max_length=128)
    night_start_local: time | None = None
    night_end_local: time | None = None
    large_threshold_ngn: Decimal | None = None

    @field_validator("night_start_local", "night_end_local", mode="before")
    @classmethod
    def local_minute(cls, value: object) -> time | None:
        if value is None:
            return None
        if not isinstance(value, str) or re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", value) is None:
            raise ValueError("Use HH:MM local time without an offset")
        return time.fromisoformat(value)

    @field_validator("large_threshold_ngn", mode="before")
    @classmethod
    def exact_threshold(cls, value: object) -> Decimal | None:
        if value is None:
            return None
        return ngn_amount(value)

    @model_validator(mode="after")
    def complete_configuration(self) -> Self:
        if self.night_guard_enabled and (
            self.night_start_local is None
            or self.night_end_local is None
            or self.night_start_local == self.night_end_local
        ):
            raise ValueError("Night Guard needs distinct local start and end times")
        if self.large_transaction_enabled and self.large_threshold_ngn is None:
            raise ValueError("Large Transaction Shield needs an NGN threshold")
        return self
