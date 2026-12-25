from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class BillProductItem(BaseModel):
    model_config = ConfigDict(frozen=True)

    code: str
    name: str
    price: str | None = None
    subtitle: str


class BillProviderItem(BaseModel):
    model_config = ConfigDict(frozen=True)

    code: str
    name: str
    category: Literal["electricity", "education", "airtime", "data"]
    products: list[BillProductItem]


class BillCatalogResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    electricity: list[BillProviderItem]
    education: list[BillProviderItem]
    airtime: list[BillProviderItem]
    data: list[BillProviderItem]


class BillVerifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    category: Literal["electricity", "education"]
    provider_code: str = Field(min_length=2, max_length=32)
    product_code: str = Field(min_length=2, max_length=48)
    recipient_ref: str = Field(min_length=8, max_length=32)


class BillVerifyResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    valid: bool
    customer_name: str
    address_or_detail: str
    provider_name: str
    product_name: str
    min_amount: str
    demo_simulation: Literal[True] = True


class BillPayRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    category: Literal["electricity", "education", "airtime", "data"]
    provider_code: str = Field(min_length=2, max_length=32)
    product_code: str = Field(min_length=2, max_length=48)
    recipient_ref: str = Field(min_length=6, max_length=64)
    recipient_name: str | None = Field(default=None, max_length=120)
    amount: str | None = Field(default=None, max_length=20)
    quantity: int = Field(default=1, ge=1, le=5)


class BillPaymentResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID
    category: Literal["electricity", "education", "airtime", "data"]
    provider_code: str
    provider_name: str
    product_code: str
    product_name: str
    recipient_ref: str
    recipient_name: str | None
    amount: str
    currency: Literal["NGN"]
    status: str
    token_or_pin: str | None
    serial_number: str | None
    units: str | None
    reference: str
    created_at: datetime
