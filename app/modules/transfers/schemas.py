from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, SecretStr


class TransferIntentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    beneficiary_id: UUID
    amount: str = Field(min_length=1, max_length=20)
    currency: Literal["NGN"]


class TransferIntentResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID
    beneficiary_id: UUID | None
    amount: str
    currency: Literal["NGN"]
    state: Literal["CREATED", "SUBMITTING", "OUTCOME_UNKNOWN", "SUCCEEDED", "REJECTED"]
    execution_available: bool = False
    reconciliation_available: bool = False
    created_at: datetime


class TransferHistoryItem(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID
    beneficiary_id: UUID | None
    amount: str
    currency: Literal["NGN"]
    state: Literal["CREATED", "SUBMITTING", "OUTCOME_UNKNOWN", "SUCCEEDED", "REJECTED"]
    created_at: datetime
    completed_at: datetime | None


class TransferHistoryPage(BaseModel):
    model_config = ConfigDict(frozen=True)

    items: list[TransferHistoryItem]
    next_cursor: str | None


class TransferExecutionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    password: SecretStr = Field(min_length=1, max_length=256)
