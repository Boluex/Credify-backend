import re
from datetime import date, datetime
from typing import Literal, Self
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator

CONSENT_VERSION = "demo-self-declared-v1"
KycKind = Literal["bvn", "nin"]
KycStatus = Literal[
    "SUBMITTED", "UNDER_REVIEW", "APPROVED_BY_ADMIN_FOR_DEMO", "REJECTED", "WITHDRAWN", "EXPIRED"
]
ReviewReason = Literal[
    "demo_review_completed", "incomplete_information", "inconsistent_information"
]


class SubmissionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: KycKind
    identifier: SecretStr = Field(min_length=11, max_length=11)
    legal_name: SecretStr = Field(min_length=2, max_length=100)
    date_of_birth: date = Field(repr=False)
    consent: bool = Field(strict=True)
    demo_data_only: bool = Field(strict=True)
    consent_version: Literal[CONSENT_VERSION]

    @field_validator("identifier")
    @classmethod
    def validate_identifier_shape(cls, value: SecretStr) -> SecretStr:
        raw = value.get_secret_value()
        if not re.fullmatch(r"[0-9]{11}", raw) or len(set(raw)) == 1:
            raise ValueError(
                "Use an eleven-digit synthetic identifier without repeated-only digits"
            )
        return value

    @field_validator("legal_name")
    @classmethod
    def validate_name(cls, value: SecretStr) -> SecretStr:
        raw = value.get_secret_value()
        if any(ord(character) < 32 for character in raw):
            raise ValueError("Use a name without control characters")
        raw = " ".join(raw.split())
        if len(raw) < 2 or not any(character.isalpha() for character in raw):
            raise ValueError("Provide a synthetic name")
        return SecretStr(raw)

    @field_validator("date_of_birth")
    @classmethod
    def validate_calendar_date(cls, value: date) -> date:
        if value.year < 1900 or value > datetime.now(ZoneInfo("Africa/Lagos")).date():
            raise ValueError("Provide a calendar date between 1900 and today")
        return value

    @field_validator("date_of_birth", mode="before")
    @classmethod
    def require_iso_calendar_date(cls, value):
        if isinstance(value, date) and not isinstance(value, datetime):
            return value
        if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            raise ValueError("Use an ISO calendar date: YYYY-MM-DD")
        return value

    @field_validator("consent", "demo_data_only")
    @classmethod
    def require_explicit_acknowledgement(cls, value: bool) -> bool:
        if value is not True:
            raise ValueError(
                "Explicit collection consent and synthetic-data acknowledgement are required"
            )
        return value


class RevisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(ge=1, strict=True)


class ReviewRequest(RevisionRequest):
    decision: Literal["APPROVED_BY_ADMIN_FOR_DEMO", "REJECTED"]
    reason_code: ReviewReason

    @model_validator(mode="after")
    def decision_matches_reason(self) -> Self:
        if (self.decision == "APPROVED_BY_ADMIN_FOR_DEMO") != (
            self.reason_code == "demo_review_completed"
        ):
            raise ValueError("Choose a reason that matches the demo review decision")
        return self


class SubmissionResponse(BaseModel):
    id: UUID
    user_id: UUID
    kind: KycKind
    status: KycStatus
    revision: int
    masked_identifier: str | None
    data_available: bool
    data_state: Literal["AVAILABLE", "EXPIRED", "PURGED"]
    consent_version: str
    consented_at: datetime
    created_at: datetime
    expires_at: datetime
    purged_at: datetime | None
    reviewer_id: UUID | None
    reviewed_at: datetime | None
    reason_code: ReviewReason | None
    assessment_scope: Literal["SELF_DECLARED_DEMO"] = "SELF_DECLARED_DEMO"
    officially_verified: Literal[False] = False


class SensitiveResponse(BaseModel):
    submission_id: UUID
    kind: KycKind
    identifier: str = Field(repr=False)
    legal_name: str = Field(repr=False)
    date_of_birth: date = Field(repr=False)
    assessment_scope: Literal["SELF_DECLARED_DEMO"] = "SELF_DECLARED_DEMO"
    officially_verified: Literal[False] = False
