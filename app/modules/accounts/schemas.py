from typing import Literal

from pydantic import BaseModel, ConfigDict


class WalletResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    purpose: Literal["primary_wallet"]
    is_active: bool
    currency: Literal["NGN"]
    balance: str
