from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class BeneficiaryCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    recipient_user_id: UUID


class BeneficiaryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True, frozen=True)

    id: UUID
    recipient_user_id: UUID
    created_at: datetime
