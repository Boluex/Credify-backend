from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response

from app.modules.accounts.beneficiaries import (
    add_beneficiary,
    list_beneficiaries,
    remove_beneficiary,
)
from app.modules.accounts.beneficiary_schemas import BeneficiaryCreate, BeneficiaryResponse
from app.modules.identity.router import CurrentUser, DatabaseSession

router = APIRouter(prefix="/beneficiaries", tags=["Beneficiaries"])


@router.get("", response_model=list[BeneficiaryResponse])
def beneficiary_list(
    authenticated: CurrentUser,
    session: DatabaseSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[BeneficiaryResponse]:
    return [
        BeneficiaryResponse.model_validate(row)
        for row in list_beneficiaries(session, authenticated.user.id, limit)
    ]


@router.post("", response_model=BeneficiaryResponse)
def beneficiary_add(
    data: BeneficiaryCreate,
    response: Response,
    authenticated: CurrentUser,
    session: DatabaseSession,
    request: Request,
) -> BeneficiaryResponse:
    row, created = add_beneficiary(
        session,
        authenticated,
        data.recipient_user_id,
        request.app.state.settings.demo_tier_policy,
    )
    response.status_code = 201 if created else 200
    return BeneficiaryResponse.model_validate(row)


@router.delete("/{beneficiary_id}", status_code=204, response_class=Response)
def beneficiary_remove(
    beneficiary_id: UUID,
    authenticated: CurrentUser,
    session: DatabaseSession,
) -> Response:
    remove_beneficiary(session, authenticated, beneficiary_id)
    return Response(status_code=204)
