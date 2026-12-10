import hashlib
import re
from datetime import date, datetime
from decimal import Decimal
from typing import Literal, Self
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

MAX_AMOUNT = Decimal("9999999999999999.99")
LAGOS = ZoneInfo("Africa/Lagos")


def ngn_amount(value: object) -> Decimal:
    """Accept exact NGN values only; never round a transfer or accept a float."""
    if not isinstance(value, (str, Decimal)):
        raise ValueError("Use a decimal string for NGN amounts")
    if isinstance(value, str) and not re.fullmatch(r"[0-9]{1,16}(?:\.[0-9]{1,2})?", value):
        raise ValueError("Use a positive NGN amount with at most two decimal places")
    amount = Decimal(value)
    if (
        not amount.is_finite()
        or amount <= 0
        or amount > MAX_AMOUNT
        or amount.as_tuple().exponent < -2
    ):
        raise ValueError("Use a positive NGN amount with at most two decimal places")
    return amount.quantize(Decimal("0.01"))


def business_day(now: datetime) -> date:
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("An aware timestamp is required")
    return now.astimezone(LAGOS).date()


class TierRule(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    tier: int = Field(ge=1, le=3, strict=True)
    approved_kinds: tuple[Literal["bvn", "nin"], ...] = Field(min_length=1, max_length=2)
    require_contact_verified: bool = Field(strict=True)
    per_transfer_ngn: Decimal
    daily_ngn: Decimal

    @field_validator("per_transfer_ngn", "daily_ngn", mode="before")
    @classmethod
    def exact_money(cls, value: object) -> Decimal:
        return ngn_amount(value)

    @model_validator(mode="after")
    def consistent_rule(self) -> Self:
        if len(set(self.approved_kinds)) != len(self.approved_kinds):
            raise ValueError("Do not repeat an evidence kind")
        if self.per_transfer_ngn > self.daily_ngn:
            raise ValueError("The per-transfer cap cannot exceed the daily cap")
        return self


class DemoTierPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    enabled: bool = Field(default=False, strict=True)
    version: str = Field(default="demo-v1", pattern=r"^[a-zA-Z0-9._-]{1,64}$")
    currency: Literal["NGN"] = "NGN"
    timezone: Literal["Africa/Lagos"] = "Africa/Lagos"
    rules: tuple[TierRule, ...] = ()

    @model_validator(mode="after")
    def complete_ordered_rules(self) -> Self:
        if not self.rules and not self.enabled:
            return self
        if tuple(rule.tier for rule in self.rules) != (1, 2, 3):
            raise ValueError("Configure exactly tiers 1, 2 and 3 in order")
        for lower, higher in zip(self.rules, self.rules[1:], strict=False):
            if (
                not set(lower.approved_kinds).issubset(higher.approved_kinds)
                or (lower.require_contact_verified and not higher.require_contact_verified)
                or lower.per_transfer_ngn > higher.per_transfer_ngn
                or lower.daily_ngn > higher.daily_ngn
            ):
                raise ValueError("Higher demo tiers must retain prerequisites and not lower caps")
        return self

    @property
    def digest(self) -> str:
        return hashlib.sha256(self.model_dump_json().encode()).hexdigest()
