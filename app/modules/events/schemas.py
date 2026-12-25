from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

ExpiryOption = Literal["2_weeks", "3_weeks", "1_month", "2_months"]


class EventTierCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(min_length=2, max_length=48)
    description: str = Field(default="", max_length=200)
    price: str = Field(min_length=1, max_length=20)
    quantity: int = Field(ge=1, le=100000)


class EventCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    title: str = Field(min_length=3, max_length=120)
    description: str = Field(min_length=5, max_length=1500)
    venue: str = Field(min_length=3, max_length=160)
    category: str = Field(default="Concert", min_length=2, max_length=32)
    starts_at: datetime
    expected_attendance: int = Field(ge=1, le=500000)
    expiry_option: ExpiryOption = "1_month"
    tiers: list[EventTierCreate] = Field(min_length=1, max_length=6)


class EventTierResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID
    name: str
    description: str
    price: str
    currency: Literal["NGN"] = "NGN"
    quantity_total: int
    quantity_sold: int
    quantity_remaining: int
    share_url: str


class EventResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID
    code: str
    organizer_user_id: UUID
    organizer_name: str
    title: str
    description: str
    venue: str
    category: str
    starts_at: datetime
    expected_attendance: int
    expiry_option: ExpiryOption
    expires_at: datetime
    is_expired: bool
    status: Literal["PUBLISHED", "CANCELLED"]
    share_url: str
    total_capacity: int
    total_sold: int
    total_revenue: str | None = None
    subwallet_account_number: str | None = None
    subwallet_balance: str | None = None
    total_withdrawn: str | None = None
    is_organizer: bool = False
    tiers: list[EventTierResponse]
    created_at: datetime


class TicketPurchaseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    tier_id: UUID
    quantity: int = Field(default=1, ge=1, le=10)
    attendee_name: str = Field(min_length=2, max_length=120)


class EventTicketResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID
    event_id: UUID
    event_title: str
    event_venue: str
    event_starts_at: datetime
    tier_id: UUID
    tier_name: str
    attendee_name: str
    ticket_code: str
    amount: str
    currency: Literal["NGN"] = "NGN"
    status: Literal["VALID", "CHECKED_IN"]
    created_at: datetime
    checked_in_at: datetime | None = None


class TicketCheckInRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    ticket_code: str = Field(min_length=6, max_length=40)


class EventWithdrawalResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID
    event_id: UUID
    reference: str
    amount: str
    currency: Literal["NGN"] = "NGN"
    event_subwallet_balance: str
    main_wallet_balance: str
    created_at: datetime


class PublicEventResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID
    code: str
    organizer_name: str
    title: str
    description: str
    venue: str
    category: str
    starts_at: datetime
    expected_attendance: int
    expiry_option: ExpiryOption
    expires_at: datetime
    is_expired: bool
    tiers: list[EventTierResponse]


class PublicCheckoutCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    tier_id: UUID
    quantity: int = Field(default=1, ge=1, le=10)
    attendee_name: str = Field(min_length=2, max_length=120)
    buyer_contact: str = Field(min_length=5, max_length=120)


class PublicCheckoutSessionResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    checkout_code: str
    event_code: str
    event_title: str
    tier_name: str
    quantity: int
    attendee_name: str
    buyer_contact: str
    amount: str
    currency: Literal["NGN"] = "NGN"
    bank_name: str
    account_number: str
    account_name: str
    status: Literal["PENDING", "CONFIRMED", "EXPIRED"]
    expires_at: datetime


class PublicCheckoutConfirmResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    checkout_code: str
    status: Literal["CONFIRMED"]
    amount: str
    currency: Literal["NGN"] = "NGN"
    event_title: str
    event_code: str
    tickets: list[EventTicketResponse]
