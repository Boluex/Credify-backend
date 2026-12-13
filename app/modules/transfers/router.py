from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request, Response

from app.integrations.fineract.adapter import CoreBankingAdapter
from app.modules.accounts.dependencies import get_transfer_core_adapter
from app.modules.identity.router import CurrentUser, DatabaseSession, check_attempt
from app.modules.shield.challenges import confirm_details, issue_challenge
from app.modules.shield.schemas import (
    ChallengeConfirmRequest,
    ChallengeIssueRequest,
    ChallengeResponse,
)
from app.modules.transfers.execution import execute_transfer, reconcile_known_receipt
from app.modules.transfers.schemas import (
    TransferExecutionRequest,
    TransferHistoryPage,
    TransferIntentCreate,
    TransferIntentResponse,
)
from app.modules.transfers.service import (
    create_transfer_intent,
    get_transfer_intent,
    list_transfer_history,
    transfer_intent_response,
)

router = APIRouter(prefix="/transfers", tags=["Transfer intents"])
TransferCoreAdapter = Annotated[CoreBankingAdapter, Depends(get_transfer_core_adapter)]


@router.post("/{workflow_id}/shield/challenges", response_model=ChallengeResponse, status_code=201)
def shield_challenge_issue(
    workflow_id: UUID,
    data: ChallengeIssueRequest,
    request: Request,
    authenticated: CurrentUser,
    session: DatabaseSession,
) -> ChallengeResponse:
    check_attempt(request, "shield_challenge", authenticated.user.contact)
    return issue_challenge(
        session,
        authenticated,
        workflow_id,
        data.password.get_secret_value(),
        request.app.state.passwords,
    )


@router.post(
    "/{workflow_id}/shield/challenges/{challenge_id}/confirm",
    response_model=ChallengeResponse,
)
def shield_challenge_confirm(
    workflow_id: UUID,
    challenge_id: UUID,
    data: ChallengeConfirmRequest,
    request: Request,
    authenticated: CurrentUser,
    session: DatabaseSession,
) -> ChallengeResponse:
    check_attempt(request, "shield_challenge", authenticated.user.contact)
    return confirm_details(
        session, authenticated, workflow_id, challenge_id, data, request.app.state.passwords
    )


@router.get("", response_model=TransferHistoryPage)
def transfer_history_list(
    authenticated: CurrentUser,
    session: DatabaseSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    cursor: Annotated[str | None, Query(max_length=512)] = None,
) -> TransferHistoryPage:
    return list_transfer_history(session, authenticated.user.id, limit=limit, cursor=cursor)


@router.post("", response_model=TransferIntentResponse)
def transfer_intent_create(
    data: TransferIntentCreate,
    response: Response,
    authenticated: CurrentUser,
    session: DatabaseSession,
    request: Request,
    idempotency_key: Annotated[UUID, Header(alias="Idempotency-Key")],
) -> TransferIntentResponse:
    row, created = create_transfer_intent(
        session,
        authenticated,
        data,
        idempotency_key,
        request.app.state.settings.demo_tier_policy,
    )
    response.status_code = 202 if created else 200
    return transfer_intent_response(
        row,
        execution_enabled=request.app.state.settings.transfer_execution_enabled
        and request.app.state.settings.demo_tier_policy.enabled,
    )


@router.get("/{workflow_id}", response_model=TransferIntentResponse)
def transfer_intent_get(
    workflow_id: UUID,
    request: Request,
    authenticated: CurrentUser,
    session: DatabaseSession,
) -> TransferIntentResponse:
    row = get_transfer_intent(session, authenticated.user.id, workflow_id)
    settings = request.app.state.settings
    return transfer_intent_response(
        row,
        execution_enabled=settings.transfer_execution_enabled and settings.demo_tier_policy.enabled,
    )


@router.post("/{workflow_id}/execute", response_model=TransferIntentResponse)
def transfer_intent_execute(
    workflow_id: UUID,
    data: TransferExecutionRequest,
    request: Request,
    response: Response,
    authenticated: CurrentUser,
    session: DatabaseSession,
    adapter: TransferCoreAdapter,
) -> TransferIntentResponse:
    settings = request.app.state.settings
    check_attempt(request, "transfer_reauth", authenticated.user.contact)
    row = execute_transfer(
        session,
        authenticated,
        workflow_id,
        data.password.get_secret_value(),
        adapter,
        request.app.state.passwords,
        settings.demo_tier_policy,
    )
    if row.state in {"SUBMITTING", "OUTCOME_UNKNOWN"}:
        response.status_code = 202
    return transfer_intent_response(
        row,
        execution_enabled=settings.transfer_execution_enabled and settings.demo_tier_policy.enabled,
    )


@router.post("/{workflow_id}/reconcile", response_model=TransferIntentResponse)
def transfer_intent_reconcile(
    workflow_id: UUID,
    data: TransferExecutionRequest,
    request: Request,
    response: Response,
    authenticated: CurrentUser,
    session: DatabaseSession,
    adapter: TransferCoreAdapter,
) -> TransferIntentResponse:
    """Verify a saved receipt by read only; this route never submits a transfer."""
    check_attempt(request, "transfer_reauth", authenticated.user.contact)
    row = reconcile_known_receipt(
        session,
        authenticated,
        workflow_id,
        data.password.get_secret_value(),
        adapter,
        request.app.state.passwords,
    )
    if row.state == "OUTCOME_UNKNOWN":
        response.status_code = 202
    settings = request.app.state.settings
    return transfer_intent_response(
        row,
        execution_enabled=settings.transfer_execution_enabled and settings.demo_tier_policy.enabled,
    )
