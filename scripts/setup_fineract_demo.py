"""Configure only Credify's isolated local core; persist progress before mutations."""

import argparse
import fcntl
import json
import os
from datetime import datetime
from pathlib import Path
from uuid import UUID, uuid4, uuid5
from zoneinfo import ZoneInfo

from pydantic import SecretStr

from app.integrations.fineract.adapter import CoreBankingAdapter, positive_id
from app.integrations.fineract.client import FineractClient
from app.integrations.fineract.config import FineractSettings
from app.integrations.fineract.errors import (
    CoreAuthenticationError,
    CoreBankingError,
    CoreNotFound,
    CoreRejected,
)

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / ".local" / "fineract" / "demo.json"


class DemoSetup:
    def __init__(self, client: FineractClient):
        self.client = client
        if MANIFEST.exists():
            self.state = json.loads(MANIFEST.read_text())
        else:
            self.state = {"namespace": str(uuid4()), "commands": {}}
            self.save()
        self.namespace = UUID(self.state["namespace"])
        self.adapter = CoreBankingAdapter(client)
        self.today = datetime.now(ZoneInfo("Africa/Lagos")).date()

    def save(self) -> None:
        temporary = MANIFEST.with_suffix(".tmp")
        descriptor = os.open(temporary, os.O_CREAT | os.O_TRUNC | os.O_WRONLY, 0o600)
        with os.fdopen(descriptor, "w") as output:
            json.dump(self.state, output, indent=2)
        temporary.replace(MANIFEST)

    def command(self, label: str, path: str, payload: dict, **kwargs) -> dict:
        previous = self.state["commands"].get(label)
        if previous:
            if previous["state"] == "completed":
                return previous["result"]
            raise SystemExit(
                f"Demo command '{label}' needs outcome review; it will not be retried."
            )
        self.state["commands"][label] = {"state": "submitting"}
        self.save()
        try:
            result = self.client.command(
                path, payload, idempotency_key=str(uuid5(self.namespace, label)), **kwargs
            )
        except CoreRejected:
            self.state["commands"][label] = {"state": "rejected"}
            self.save()
            raise
        # Persist only identifiers, never upstream changes (password changes can echo credentials).
        result = {key: result[key] for key in ("resourceId", "commandId") if key in result}
        self.state["commands"][label] = {"state": "completed", "result": result}
        self.save()
        return result

    def named_resource(self, path: str, name: str, payload: dict) -> int:
        rows = self.client.get(path)
        if isinstance(rows, dict):
            rows = rows.get("pageItems", [])
        matches = [row for row in rows if row.get("name") == name]
        if len(matches) > 1:
            raise SystemExit("Duplicate named demo resource requires review.")
        if matches:
            return positive_id(matches[0]["id"])
        return positive_id(self.command(f"create:{name}", path, payload)["resourceId"])

    def configure_product(self) -> int:
        currencies = self.client.get("currencies")
        selected = [row["code"] for row in currencies.get("selectedCurrencyOptions", [])]
        if "NGN" not in selected:
            self.command(
                "enable-ngn", "currencies", {"currencies": [*selected, "NGN"]}, method="PUT"
            )

        accounts = {}
        for kind, number, code in [
            ("asset", 1, "11001"),
            ("liability", 2, "21001"),
            ("income", 4, "41001"),
            ("expense", 5, "51001"),
        ]:
            name = f"Credify Demo {kind.title()}"
            accounts[kind] = self.named_resource(
                "glaccounts",
                name,
                {
                    "name": name,
                    "glCode": code,
                    "type": number,
                    "usage": 1,
                    "manualEntriesAllowed": True,
                    "description": "Isolated Credify demo accounting",
                },
            )
        template = self.client.get("savingsproducts/template")
        activity_template = self.client.get("financialactivityaccounts/template")
        if not any(
            item["id"] == 200 and item.get("name") == "liabilityTransfer"
            for item in activity_template.get("financialActivityOptions", [])
        ):
            raise SystemExit("Live financial activity template does not match liability transfer.")
        activity_mappings = self.client.get("financialactivityaccounts")
        if not any(item["financialActivityData"]["id"] == 200 for item in activity_mappings):
            self.command(
                "liability-transfer-mapping",
                "financialactivityaccounts",
                {
                    "financialActivityId": 200,
                    "glAccountId": accounts["liability"],
                },
            )
        # Validate the source-derived enum values against the actual running template.
        enums = {
            "interestCompoundingPeriodTypeOptions": 1,
            "interestPostingPeriodTypeOptions": 4,
            "interestCalculationTypeOptions": 1,
            "interestCalculationDaysInYearTypeOptions": 365,
            "accountingRuleOptions": 2,
        }
        for key, expected in enums.items():
            if expected not in [item["id"] for item in template.get(key, [])]:
                raise SystemExit(
                    f"Live savings template differs at {key}; review before creating product."
                )
        name = "Credify Demo NGN Savings"
        return self.named_resource(
            "savingsproducts",
            name,
            {
                "name": name,
                "shortName": "CRNG",
                "description": "Synthetic internal-transfer demo only",
                "currencyCode": "NGN",
                "digitsAfterDecimal": 2,
                "inMultiplesOf": 0,
                "nominalAnnualInterestRate": "0",
                "interestCompoundingPeriodType": 1,
                "interestPostingPeriodType": 4,
                "interestCalculationType": 1,
                "interestCalculationDaysInYearType": 365,
                "accountingRule": 2,
                "minRequiredOpeningBalance": "0",
                "withdrawalFeeForTransfers": False,
                "allowOverdraft": False,
                "enforceMinRequiredBalance": False,
                "withHoldTax": False,
                "locale": "en",
                "savingsReferenceAccountId": accounts["asset"],
                "overdraftPortfolioControlId": accounts["asset"],
                "savingsControlAccountId": accounts["liability"],
                "transfersInSuspenseAccountId": accounts["liability"],
                "interestOnSavingsAccountId": accounts["expense"],
                "writeOffAccountId": accounts["expense"],
                "incomeFromFeeAccountId": accounts["income"],
                "incomeFromPenaltyAccountId": accounts["income"],
                "incomeFromInterestId": accounts["income"],
            },
        )

    def configure_customer(self, label: str, office_id: int, product_id: int) -> dict:
        external_id = str(uuid5(self.namespace, f"client:{label}"))
        try:
            customer = self.client.get(f"clients/external-id/{external_id}")
            client_id = positive_id(customer["id"])
        except CoreNotFound:
            result = self.command(
                f"client:{label}:person-v2",
                "clients",
                {
                    "officeId": office_id,
                    "legalFormId": 1,
                    "externalId": external_id,
                    "firstname": "CredifyDemo",
                    "lastname": label,
                    "active": True,
                    "activationDate": self.today.isoformat(),
                    "dateFormat": "yyyy-MM-dd",
                    "locale": "en",
                },
            )
            client_id = positive_id(result["resourceId"])
        account_external_id = str(uuid5(self.namespace, f"account:{label}"))
        try:
            account = self.client.get(f"savingsaccounts/external-id/{account_external_id}")
            account_id = positive_id(account["id"])
        except CoreNotFound:
            result = self.command(
                f"account:{label}",
                "savingsaccounts",
                {
                    "clientId": client_id,
                    "productId": product_id,
                    "externalId": account_external_id,
                    "submittedOnDate": self.today.isoformat(),
                    "dateFormat": "yyyy-MM-dd",
                    "locale": "en",
                },
            )
            account_id = positive_id(result["resourceId"])
        account = self.client.get(f"savingsaccounts/{account_id}")
        status_id = account["status"]["id"]
        if status_id == 100:
            self.command(
                f"approve:{label}",
                f"savingsaccounts/{account_id}",
                {
                    "approvedOnDate": self.today.isoformat(),
                    "dateFormat": "yyyy-MM-dd",
                    "locale": "en",
                },
                params={"command": "approve"},
            )
            status_id = 200
        if status_id == 200:
            self.command(
                f"activate:{label}",
                f"savingsaccounts/{account_id}",
                {
                    "activatedOnDate": self.today.isoformat(),
                    "dateFormat": "yyyy-MM-dd",
                    "locale": "en",
                },
                params={"command": "activate"},
            )
        if not self.adapter.get_account(account_id).status.active:
            raise SystemExit(
                "Demo savings account is not active; no financial fixture was created."
            )
        return {"office_id": office_id, "client_id": client_id, "account_id": account_id}

    def run(self) -> None:
        offices = self.client.get("offices")
        office_id = positive_id(offices[0]["id"])
        product_id = self.configure_product()
        self.state["product_id"] = product_id
        for label in ("Sender", "Recipient"):
            self.state[label.lower()] = self.configure_customer(label, office_id, product_id)
            self.save()
        # This is an explicit synthetic ledger fixture, not an external funding rail.
        sender = self.state["sender"]
        payment_type_id = self.named_resource(
            "paymenttypes",
            "Credify Demo Synthetic",
            {
                "name": "Credify Demo Synthetic",
                "description": "Synthetic ledger fixture only",
                "isCashPayment": True,
                "position": 1,
            },
        )
        self.state["payment_type_id"] = payment_type_id
        self.save()
        self.command(
            "synthetic-opening-deposit:payment-v2",
            f"savingsaccounts/{sender['account_id']}/transactions",
            {
                "transactionDate": self.today.isoformat(),
                "transactionAmount": "10000.00",
                "paymentTypeId": payment_type_id,
                "dateFormat": "yyyy-MM-dd",
                "locale": "en",
            },
            params={"command": "deposit"},
        )
        print("Configured NGN cash accounting and two active synthetic demo savings accounts.")
        print("Demo references saved locally; no passwords or identity data displayed.")


def rotate_initial_password(settings: FineractSettings) -> None:
    try:
        with FineractClient(settings) as client:
            client.get("offices")
        print("Generated local API credential is already active.")
        return
    except CoreAuthenticationError:
        # Public upstream installation credential is used only by this explicit
        # loopback bootstrap operation, never as a runtime authentication fallback.
        bootstrap = settings.model_copy(update={"password": SecretStr("password")})
    with FineractClient(bootstrap) as client:
        users = client.get("users")
        matches = [row for row in users if row["username"] == settings.username.get_secret_value()]
        if len(matches) != 1:
            raise SystemExit("Could not uniquely identify the local bootstrap administrator.")
        password = settings.password.get_secret_value()
        client.command(
            f"users/{positive_id(matches[0]['id'])}/pwd",
            {
                "password": password,
                "repeatPassword": password,
            },
            idempotency_key=str(uuid4()),
        )
    with FineractClient(settings) as client:
        client.get("offices")
    print("Rotated initial local administrator password and verified the generated credential.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rotate-initial-password", action="store_true")
    parser.add_argument("--seed-demo", action="store_true")
    args = parser.parse_args()
    settings = FineractSettings()
    if (
        settings.base_url != "https://127.0.0.1:58443/fineract-provider/api/v1/"
        or settings.tenant != "default"
    ):
        raise SystemExit("This helper runs only against the dedicated Credify loopback demo.")
    if not args.rotate_initial_password and not args.seed_demo:
        parser.error("Choose an explicit local setup operation")
    with (MANIFEST.parent / "setup.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("Another local setup process is running.") from None
        try:
            if args.rotate_initial_password:
                rotate_initial_password(settings)
            if args.seed_demo:
                with FineractClient(settings) as client:
                    DemoSetup(client).run()
        except CoreBankingError as exc:
            raise SystemExit(
                f"Local core setup stopped: {exc.code}. Review outcome before rerunning."
            ) from None


if __name__ == "__main__":
    main()
