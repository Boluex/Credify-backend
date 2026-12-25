from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet
from pydantic import SecretStr

from app.core.tier_policy import DemoTierPolicy
from app.integrations.fineract.adapter import SavingsAccount, TransferReceipt
from app.integrations.fineract.errors import CoreRejected
from app.modules.accounts.dependencies import (
    get_core_adapter,
    get_sandbox_core_adapter,
    get_transfer_core_adapter,
)
from app.modules.kyc.crypto import KycCipher
from app.modules.kyc.schemas import CONSENT_VERSION

pytestmark = pytest.mark.integration


class SandboxFakeCore:
    """In-memory Fineract double preserving real balances for integration testing."""

    def __init__(self):
        self._next_client = 100
        self._next_account = 200
        self._next_tx = 500
        self.clients: dict[int, dict] = {}
        self.accounts: dict[int, dict] = {}
        self.transfers: list[dict] = []

    def create_client(
        self, *, external_id, office_id, first_name, last_name, activation_date, operation_key
    ):
        cid = self._next_client
        self._next_client += 1
        self.clients[cid] = {
            "id": cid,
            "externalId": str(external_id),
            "officeId": office_id,
            "active": True,
        }
        return cid

    def get_client(self, client_id):
        return self.clients[client_id]

    def create_savings_account(
        self, *, external_id, client_id, product_id, submitted_on, operation_key
    ):
        aid = self._next_account
        self._next_account += 1
        self.accounts[aid] = {
            "id": aid,
            "clientId": client_id,
            "savingsProductId": product_id,
            "externalId": str(external_id),
            "accountNo": f"{aid:09d}",
            "active": False,
            "balance": Decimal("0.00"),
        }
        return aid

    def approve_account(self, account_id, on_date, operation_key):
        return None

    def activate_account(self, account_id, on_date, operation_key):
        self.accounts[account_id]["active"] = True

    def get_account(self, account_id) -> SavingsAccount:
        row = self.accounts[account_id]
        return SavingsAccount.model_validate(
            {
                "id": row["id"],
                "clientId": row["clientId"],
                "savingsProductId": row["savingsProductId"],
                "externalId": row["externalId"],
                "accountNo": row["accountNo"],
                "currency": {"code": "NGN", "decimalPlaces": 2},
                "status": {"active": row["active"]},
                "summary": {"accountBalance": row["balance"]},
            }
        )

    def get_account_by_external_id(self, external_id) -> SavingsAccount:
        for row in self.accounts.values():
            if row["externalId"] == str(external_id):
                return self.get_account(row["id"])
        raise AssertionError("Account not found")

    def deposit(self, *, account_id, amount, on_date, operation_key, payment_type_id=1) -> int:
        self.accounts[account_id]["balance"] += amount
        tx = self._next_tx
        self._next_tx += 1
        return tx

    def withdraw(self, *, account_id, amount, on_date, operation_key, payment_type_id=1) -> int:
        if self.accounts[account_id]["balance"] < amount:
            raise CoreRejected("insufficient_funds")
        self.accounts[account_id]["balance"] -= amount
        tx = self._next_tx
        self._next_tx += 1
        return tx

    def submit_transfer(
        self, *, sender, recipient, amount, currency, on_date, transfer_id, operation_key
    ) -> TransferReceipt:
        if self.accounts[sender.account_id]["balance"] < amount:
            raise CoreRejected("insufficient_funds")
        self.accounts[sender.account_id]["balance"] -= amount
        self.accounts[recipient.account_id]["balance"] += amount
        detail_id = self._next_tx
        self._next_tx += 1
        self.transfers.append({"detail_id": detail_id, "amount": amount})
        return TransferReceipt(detail_id=detail_id, command_id=detail_id + 1000)


def _enable_sandbox(api) -> SandboxFakeCore:
    key = Fernet.generate_key().decode("ascii")
    api.app.state.kyc_cipher = KycCipher([SecretStr(key)])
    api.app.state.settings.environment = "development"
    api.app.state.settings.kyc_enabled = True
    api.app.state.settings.demo_sandbox_enabled = True
    api.app.state.settings.transfer_execution_enabled = True
    api.app.state.settings.demo_tier_policy = DemoTierPolicy.model_validate(
        {
            "enabled": True,
            "version": "sandbox-test-v1",
            "rules": [
                {
                    "tier": 1,
                    "approved_kinds": ["bvn"],
                    "require_contact_verified": False,
                    "per_transfer_ngn": "500000.00",
                    "daily_ngn": "1000000.00",
                },
                {
                    "tier": 2,
                    "approved_kinds": ["bvn", "nin"],
                    "require_contact_verified": False,
                    "per_transfer_ngn": "2000000.00",
                    "daily_ngn": "5000000.00",
                },
                {
                    "tier": 3,
                    "approved_kinds": ["bvn", "nin"],
                    "require_contact_verified": True,
                    "per_transfer_ngn": "5000000.00",
                    "daily_ngn": "10000000.00",
                },
            ],
        }
    )
    fake = SandboxFakeCore()
    api.app.dependency_overrides[get_core_adapter] = lambda: fake
    api.app.dependency_overrides[get_sandbox_core_adapter] = lambda: fake
    api.app.dependency_overrides[get_transfer_core_adapter] = lambda: fake
    return fake


def _register_and_verify(api, name: str, email: str, bvn: str) -> tuple[dict, dict]:
    password = "a very strong synthetic passphrase"
    reg = api.post(
        "/api/v1/auth/register",
        json={"full_name": name, "contact": email, "password": password},
    )
    assert reg.status_code == 201
    login = api.post("/api/v1/auth/login", json={"contact": email, "password": password})
    assert login.status_code == 200
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    kyc = api.post(
        "/api/v1/kyc/submissions",
        headers=headers,
        json={
            "kind": "bvn",
            "identifier": bvn,
            "legal_name": name,
            "date_of_birth": "1996-05-14",
            "consent": True,
            "demo_data_only": True,
            "consent_version": CONSENT_VERSION,
        },
    )
    assert kyc.status_code == 201
    assert kyc.json()["status"] == "APPROVED_BY_ADMIN_FOR_DEMO"

    wallet = api.post("/api/v1/accounts/me/provision", headers=headers)
    assert wallet.status_code == 201
    return headers, wallet.json()


def test_full_sandbox_kyc_wallet_funding_lookup_bills_and_events(identity_api):
    api, _, _, _ = identity_api
    _enable_sandbox(api)

    alice_headers, alice_wallet = _register_and_verify(
        api, "Alice Okonkwo", f"alice-{uuid4().hex[:8]}@example.com", "22334455667"
    )
    bob_headers, bob_wallet = _register_and_verify(
        api, "Bob Adeyemi", f"bob-{uuid4().hex[:8]}@example.com", "33445566778"
    )
    assert len(alice_wallet["account_number"]) == 10
    assert alice_wallet["account_number"] != bob_wallet["account_number"]

    # Demo funding with idempotency
    fund_key = str(uuid4())
    funded = api.post(
        "/api/v1/accounts/me/demo-fund",
        headers={**alice_headers, "Idempotency-Key": fund_key},
        json={"amount": "50000.00"},
    )
    assert funded.status_code == 201
    assert funded.json()["balance"] == "50000.00"
    replay = api.post(
        "/api/v1/accounts/me/demo-fund",
        headers={**alice_headers, "Idempotency-Key": fund_key},
        json={"amount": "50000.00"},
    )
    assert replay.status_code == 201
    assert replay.json()["balance"] == "50000.00"

    # Lookup Bob by 10-digit account number
    lookup = api.get(
        f"/api/v1/accounts/lookup?query={bob_wallet['account_number']}",
        headers=alice_headers,
    )
    assert lookup.status_code == 200
    assert lookup.json()["full_name"] == "Bob Adeyemi"

    # Electricity verification + prepaid token payment
    verified = api.post(
        "/api/v1/bills/verify",
        headers=alice_headers,
        json={
            "category": "electricity",
            "provider_code": "ikedc",
            "product_code": "prepaid",
            "recipient_ref": "45012345678",
        },
    )
    assert verified.status_code == 200
    assert verified.json()["valid"] is True

    elec = api.post(
        "/api/v1/bills/pay",
        headers={**alice_headers, "Idempotency-Key": str(uuid4())},
        json={
            "category": "electricity",
            "provider_code": "ikedc",
            "product_code": "prepaid",
            "recipient_ref": "45012345678",
            "recipient_name": verified.json()["customer_name"],
            "amount": "5000.00",
        },
    )
    assert elec.status_code == 201
    assert elec.json()["token_or_pin"] is not None
    assert elec.json()["units"].endswith("kWh")

    # JAMB UTME e-PIN purchase
    jamb = api.post(
        "/api/v1/bills/pay",
        headers={**alice_headers, "Idempotency-Key": str(uuid4())},
        json={
            "category": "education",
            "provider_code": "jamb",
            "product_code": "jamb_utme",
            "recipient_ref": "1234567890",
            "quantity": 1,
        },
    )
    assert jamb.status_code == 201
    assert jamb.json()["amount"] == "7700.00"
    assert jamb.json()["token_or_pin"] is not None
    assert jamb.json()["serial_number"] is not None

    # Bob hosts an event with Regular, Premium, Exclusive tiers
    event_resp = api.post(
        "/api/v1/events",
        headers=bob_headers,
        json={
            "title": "Lagos FinTech Night",
            "description": "Live music, networking and tech showcase in VI.",
            "venue": "Landmark Centre, Victoria Island, Lagos",
            "category": "Concert",
            "starts_at": (datetime.now(UTC) + timedelta(days=14)).isoformat(),
            "expected_attendance": 300,
            "tiers": [
                {
                    "name": "Regular",
                    "description": "Standard entry",
                    "price": "5000.00",
                    "quantity": 200,
                },
                {
                    "name": "Premium",
                    "description": "VIP seating",
                    "price": "15000.00",
                    "quantity": 80,
                },
                {
                    "name": "Exclusive",
                    "description": "Backstage table",
                    "price": "50000.00",
                    "quantity": 20,
                },
            ],
        },
    )
    assert event_resp.status_code == 201
    event_data = event_resp.json()
    premium_tier = next(t for t in event_data["tiers"] if t["name"] == "Premium")

    # Alice buys 2 Premium tickets -> Bob's wallet receives ₦30,000.00
    tickets_resp = api.post(
        f"/api/v1/events/{event_data['id']}/purchase",
        headers={**alice_headers, "Idempotency-Key": str(uuid4())},
        json={"tier_id": premium_tier["id"], "quantity": 2, "attendee_name": "Alice Okonkwo"},
    )
    assert tickets_resp.status_code == 201
    tickets = tickets_resp.json()
    assert len(tickets) == 2

    # Check balances: Alice started 50000 - 5000 (elec) - 7700 (jamb) - 30000 (tickets) = 7300.00
    alice_after = api.get("/api/v1/accounts/me", headers=alice_headers).json()
    bob_after = api.get("/api/v1/accounts/me", headers=bob_headers).json()
    assert alice_after["balance"] == "7300.00"
    assert bob_after["balance"] == "30000.00"

    # Bob checks in Alice's first ticket; duplicate check-in is rejected
    checkin = api.post(
        f"/api/v1/events/{event_data['id']}/check-in",
        headers=bob_headers,
        json={"ticket_code": tickets[0]["ticket_code"]},
    )
    assert checkin.status_code == 200
    assert checkin.json()["status"] == "CHECKED_IN"
    dup = api.post(
        f"/api/v1/events/{event_data['id']}/check-in",
        headers=bob_headers,
        json={"ticket_code": tickets[0]["ticket_code"]},
    )
    assert dup.status_code == 409

    # Unified activity feed has funding + bills + tickets for Alice and ticket sales for Bob
    alice_feed = api.get("/api/v1/activity", headers=alice_headers).json()["items"]
    bob_feed = api.get("/api/v1/activity", headers=bob_headers).json()["items"]
    assert {i["kind"] for i in alice_feed} >= {"funding", "bill", "ticket"}
    assert any(i["kind"] == "ticket" and i["direction"] == "incoming" for i in bob_feed)
