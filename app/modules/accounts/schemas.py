from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class WalletResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    purpose: Literal["primary_wallet"]
    is_active: bool
    currency: Literal["NGN"]
    balance: str
    account_number: str | None = None


class DemoFundRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    amount: str = Field(min_length=1, max_length=20)
    currency: Literal["NGN"] = "NGN"


class DemoFundResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID
    reference: str
    amount: str
    currency: Literal["NGN"]
    balance: str
    account_number: str | None = None
    created_at: datetime


class AccountLookupResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    user_id: UUID
    full_name: str
    account_number: str


class SavedBeneficiaryDirectoryItem(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID
    recipient_user_id: UUID
    full_name: str
    account_number: str | None = None
    created_at: datetime


class ActivityItem(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    kind: Literal["transfer", "funding", "bill", "ticket"]
    direction: Literal["incoming", "outgoing"]
    title: str
    subtitle: str
    amount: str
    currency: Literal["NGN"]
    status: str
    reference: str | None = None
    created_at: datetime
    metadata: dict[str, Any] = Field(default_factory=dict)


class ActivityFeedResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    items: list[ActivityItem]
