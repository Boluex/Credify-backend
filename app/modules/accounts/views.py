from decimal import Decimal, InvalidOperation
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ApplicationError
from app.integrations.fineract.adapter import CoreBankingAdapter
from app.integrations.fineract.errors import CoreBankingError
from app.modules.accounts.models import CoreAccountMapping
from app.modules.accounts.schemas import WalletResponse


def get_primary_wallet(
    session: Session, user_id: UUID, adapter: CoreBankingAdapter
) -> WalletResponse:
    mapping = session.scalar(
        select(CoreAccountMapping).where(
            CoreAccountMapping.user_id == user_id,
            CoreAccountMapping.purpose == "primary_wallet",
        )
    )
    if mapping is None:
        raise ApplicationError("account_not_found", "Primary account not found.", 404)

    try:
        account = adapter.get_account(mapping.core_account_id)
    except CoreBankingError:
        raise _account_unavailable() from None

    if (
        account.id != mapping.core_account_id
        or account.client_id != mapping.core_client_id
        or account.product_id != mapping.product_id
        or account.external_id != str(mapping.external_id)
        or account.currency.code != mapping.currency
    ):
        raise _account_unavailable()
    places = account.currency.decimal_places
    amount = account.summary.balance
    try:
        normalized = amount.quantize(Decimal(1).scaleb(-places))
    except InvalidOperation:
        raise _account_unavailable() from None
    if normalized != amount:
        raise _account_unavailable()
    balance = format(normalized, f".{places}f")
    return WalletResponse(
        purpose="primary_wallet",
        is_active=account.status.active,
        currency="NGN",
        balance=balance,
        account_number=mapping.account_number,
    )


def _account_unavailable() -> ApplicationError:
    return ApplicationError(
        "account_unavailable", "Account information is temporarily unavailable.", 503
    )
