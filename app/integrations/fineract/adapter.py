from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, ValidationError

from app.integrations.fineract.client import FineractClient
from app.integrations.fineract.errors import CoreOutcomeUnknown, CoreProtocolError


class Currency(BaseModel):
    code: str = Field(pattern=r"^[A-Z]{3}$")
    decimal_places: int = Field(alias="decimalPlaces", ge=0, le=6, strict=True)


class AccountStatus(BaseModel):
    active: bool = Field(strict=True)


class AccountSummary(BaseModel):
    balance: Decimal = Field(alias="accountBalance", allow_inf_nan=False)


class SavingsAccount(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: int = Field(gt=0, strict=True)
    client_id: int = Field(alias="clientId", gt=0, strict=True)
    product_id: int = Field(
        validation_alias=AliasChoices("savingsProductId", "productId"), gt=0, strict=True
    )
    external_id: str = Field(alias="externalId", min_length=1, max_length=100)
    account_no: str | None = Field(default=None, alias="accountNo")
    currency: Currency
    status: AccountStatus
    summary: AccountSummary


@dataclass(frozen=True)
class AccountReference:
    office_id: int
    client_id: int
    account_id: int

    def __post_init__(self) -> None:
        if any(
            type(value) is not int or value <= 0
            for value in (self.office_id, self.client_id, self.account_id)
        ):
            raise ValueError("Core account references must be positive integers")


@dataclass(frozen=True)
class TransferReceipt:
    detail_id: int
    command_id: int | None


def positive_id(value: Any) -> int:
    if type(value) is not int or value <= 0:
        raise ValueError("Expected a positive core identifier")
    return value


class CoreBankingAdapter:
    def __init__(self, client: FineractClient):
        self.client = client

    def get_client(self, client_id: int) -> dict[str, Any]:
        result = self.client.get(f"clients/{positive_id(client_id)}")
        if not isinstance(result, dict) or result.get("id") != client_id:
            raise CoreProtocolError()
        return result

    def get_client_by_external_id(self, external_id: UUID) -> dict[str, Any]:
        """Recover the exact client using Fineract's path lookup by external ID."""
        result = self.client.get(f"clients/external-id/{external_id}")
        if (
            not isinstance(result, dict)
            or result.get("externalId") != str(external_id)
            or type(result.get("id")) is not int
            or result["id"] <= 0
        ):
            raise CoreProtocolError()
        return result

    def get_account(self, account_id: int) -> SavingsAccount:
        result = self.client.get(f"savingsaccounts/{positive_id(account_id)}")
        try:
            account = SavingsAccount.model_validate(result)
            if account.id != account_id:
                raise CoreProtocolError()
            return account
        except ValidationError:
            raise CoreProtocolError() from None

    def get_account_by_external_id(self, external_id: UUID) -> SavingsAccount:
        """Recover the exact savings application using its external ID path."""
        result = self.client.get(f"savingsaccounts/external-id/{external_id}")
        try:
            account = SavingsAccount.model_validate(result)
            if account.external_id != str(external_id):
                raise CoreProtocolError()
            return account
        except ValidationError:
            raise CoreProtocolError() from None

    def create_client(
        self,
        *,
        external_id: UUID,
        office_id: int,
        first_name: str,
        last_name: str,
        activation_date: date,
        operation_key: UUID,
    ) -> int:
        result = self.client.command(
            "clients",
            {
                "officeId": positive_id(office_id),
                "legalFormId": 1,
                "externalId": str(external_id),
                "firstname": first_name,
                "lastname": last_name,
                "active": True,
                "activationDate": activation_date.isoformat(),
                "dateFormat": "yyyy-MM-dd",
                "locale": "en",
            },
            idempotency_key=str(operation_key),
        )
        return self._command_resource_id(result)

    def create_savings_account(
        self,
        *,
        external_id: UUID,
        client_id: int,
        product_id: int,
        submitted_on: date,
        operation_key: UUID,
    ) -> int:
        result = self.client.command(
            "savingsaccounts",
            {
                "clientId": positive_id(client_id),
                "productId": positive_id(product_id),
                "externalId": str(external_id),
                "submittedOnDate": submitted_on.isoformat(),
                "dateFormat": "yyyy-MM-dd",
                "locale": "en",
            },
            idempotency_key=str(operation_key),
        )
        return self._command_resource_id(result)

    def approve_account(self, account_id: int, on_date: date, operation_key: UUID) -> None:
        self._account_command(account_id, "approve", "approvedOnDate", on_date, operation_key)

    def activate_account(self, account_id: int, on_date: date, operation_key: UUID) -> None:
        self._account_command(account_id, "activate", "activatedOnDate", on_date, operation_key)

    def deposit(
        self,
        *,
        account_id: int,
        amount: Decimal,
        on_date: date,
        operation_key: UUID,
        payment_type_id: int = 1,
    ) -> int:
        return self._savings_transaction(
            account_id=account_id,
            command="deposit",
            amount=amount,
            on_date=on_date,
            operation_key=operation_key,
            payment_type_id=payment_type_id,
        )

    def withdraw(
        self,
        *,
        account_id: int,
        amount: Decimal,
        on_date: date,
        operation_key: UUID,
        payment_type_id: int = 1,
    ) -> int:
        return self._savings_transaction(
            account_id=account_id,
            command="withdrawal",
            amount=amount,
            on_date=on_date,
            operation_key=operation_key,
            payment_type_id=payment_type_id,
        )

    def _savings_transaction(
        self,
        *,
        account_id: int,
        command: str,
        amount: Decimal,
        on_date: date,
        operation_key: UUID,
        payment_type_id: int = 1,
    ) -> int:
        if (
            not isinstance(amount, Decimal)
            or not amount.is_finite()
            or amount <= 0
            or amount > Decimal("999999999999.99")
            or amount.as_tuple().exponent < -2
        ):
            raise ValueError("A positive two-decimal NGN amount is required")
        result = self.client.command(
            f"savingsaccounts/{positive_id(account_id)}/transactions",
            {
                "transactionDate": on_date.isoformat(),
                "transactionAmount": format(amount, ".2f"),
                "paymentTypeId": positive_id(payment_type_id),
                "dateFormat": "yyyy-MM-dd",
                "locale": "en",
            },
            idempotency_key=str(operation_key),
            params={"command": command},
        )
        return self._command_resource_id(result)

    def _account_command(
        self,
        account_id: int,
        command: str,
        date_field: str,
        on_date: date,
        operation_key: UUID,
    ) -> None:
        result = self.client.command(
            f"savingsaccounts/{positive_id(account_id)}",
            {date_field: on_date.isoformat(), "dateFormat": "yyyy-MM-dd", "locale": "en"},
            idempotency_key=str(operation_key),
            params={"command": command},
        )
        if self._command_resource_id(result) != account_id:
            raise CoreOutcomeUnknown()

    def submit_transfer(
        self,
        *,
        sender: AccountReference,
        recipient: AccountReference,
        amount: Decimal,
        currency: str,
        on_date: date,
        transfer_id: UUID,
        operation_key: UUID,
    ) -> TransferReceipt:
        if (
            not isinstance(amount, Decimal)
            or not amount.is_finite()
            or amount <= 0
            or amount > Decimal("999999999999.99")
            or amount.as_tuple().exponent < -2
            or currency != "NGN"
            or sender.account_id == recipient.account_id
        ):
            raise ValueError(
                "A positive two-decimal NGN amount and distinct savings accounts are required"
            )
        result = self.client.command(
            "accounttransfers",
            {
                "fromOfficeId": str(sender.office_id),
                "fromClientId": str(sender.client_id),
                "fromAccountId": str(sender.account_id),
                "fromAccountType": "2",
                "toOfficeId": str(recipient.office_id),
                "toClientId": str(recipient.client_id),
                "toAccountId": str(recipient.account_id),
                "toAccountType": "2",
                "transferAmount": format(amount, ".2f"),
                "transferDate": on_date.isoformat(),
                "dateFormat": "yyyy-MM-dd",
                "locale": "en",
                "transferDescription": f"credify:{transfer_id}",
            },
            idempotency_key=str(operation_key),
        )
        detail_id = self._command_resource_id(result)
        command_id = result.get("commandId")
        if command_id is not None:
            try:
                command_id = positive_id(command_id)
            except ValueError:
                raise CoreOutcomeUnknown() from None
        return TransferReceipt(detail_id, command_id)

    def get_transfer_transactions(self, detail_id: int) -> list[dict[str, Any]]:
        result = self.client.get(
            "accounttransfers", params={"accountDetailId": positive_id(detail_id), "limit": 100}
        )
        if (
            not isinstance(result, dict)
            or not isinstance(result.get("pageItems"), list)
            or type(result.get("totalFilteredRecords")) is not int
            or result["totalFilteredRecords"] != len(result["pageItems"])
            or not all(isinstance(item, dict) for item in result["pageItems"])
        ):
            raise CoreProtocolError()
        # Returning rows is not an assessment of financial success: the workflow
        # must validate parties, amount, currency and reversal state before resolving.
        return result["pageItems"]

    @staticmethod
    def _command_resource_id(result: dict[str, Any]) -> int:
        try:
            return positive_id(result.get("resourceId"))
        except ValueError:
            raise CoreOutcomeUnknown() from None
