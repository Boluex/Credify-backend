from datetime import date
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator


class CelebrationEvents(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mothers_day: bool = True
    fathers_day: bool = True
    workers_day: bool = True
    christmas: bool = False
    eid_al_adha: bool = False
    new_year: bool = True
    birthday: bool = True


class CelebrationUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    events: CelebrationEvents
    onboarding_completed: bool = Field(strict=True)
    birthday_month: int | None = Field(default=None, strict=True, ge=1, le=12)
    birthday_day: int | None = Field(default=None, strict=True, ge=1, le=31)

    @model_validator(mode="after")
    def valid_birthday(self) -> Self:
        supplied = self.model_fields_set & {"birthday_month", "birthday_day"}
        if supplied and supplied != {"birthday_month", "birthday_day"}:
            raise ValueError("Provide both birthday month and day")
        if (self.birthday_month is None) != (self.birthday_day is None):
            raise ValueError("Provide both birthday month and day, or clear both")
        if self.birthday_month is not None and self.birthday_day is not None:
            try:
                date(2000, self.birthday_month, self.birthday_day)
            except ValueError:
                raise ValueError("Provide a valid birthday month and day") from None
        return self


class CelebrationResponse(CelebrationUpdate):
    birthday_source: Literal["manual", "kyc"] | None
