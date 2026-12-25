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

    # Bob hosts an event with fixed expiry preset (2 weeks) and Regular/Premium/Exclusive tiers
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
            "expiry_option": "2_weeks",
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
    assert event_data["expiry_option"] == "2_weeks"
    assert event_data["subwallet_account_number"].startswith("82")
    assert event_data["subwallet_balance"] == "0.00"
    assert event_data["code"] in event_data["share_url"]
    premium_tier = next(t for t in event_data["tiers"] if t["name"] == "Premium")
    exclusive_tier = next(t for t in event_data["tiers"] if t["name"] == "Exclusive")
    assert f"tier={premium_tier['id']}" in premium_tier["share_url"]

    # Reject custom/invalid expiry option
    bad_exp = api.post(
        "/api/v1/events",
        headers=bob_headers,
        json={
            "title": "Bad Expiry",
            "description": "Invalid expiry test",
            "venue": "Lagos",
            "category": "Concert",
            "starts_at": (datetime.now(UTC) + timedelta(days=5)).isoformat(),
            "expected_attendance": 50,
            "expiry_option": "6_months",
            "tiers": [{"name": "Regular", "price": "1000.00", "quantity": 10}],
        },
    )
    assert bad_exp.status_code == 422

    # Alice buys 2 Premium tickets -> funds settle into Bob's Event Sub-Wallet (₦30,000)
    tickets_resp = api.post(
        f"/api/v1/events/{event_data['id']}/purchase",
        headers={**alice_headers, "Idempotency-Key": str(uuid4())},
        json={"tier_id": premium_tier["id"], "quantity": 2, "attendee_name": "Alice Okonkwo"},
    )
    assert tickets_resp.status_code == 201
    tickets = tickets_resp.json()
    assert len(tickets) == 2

    # External friend opens shared Remita/Flutterwave-style web checkout (no login!)
    html_page = api.get(f"/pay/event/{event_data['code']}?tier={exclusive_tier['id']}")
    assert html_page.status_code == 200
    assert "I have made the payment" in html_page.text

    pub_checkout = api.post(
        f"/api/v1/events/public/{event_data['code']}/checkout",
        json={
            "tier_id": exclusive_tier["id"],
            "quantity": 1,
            "attendee_name": "Guest Friend",
            "buyer_contact": "friend@example.com",
        },
    )
    assert pub_checkout.status_code == 201
    co_data = pub_checkout.json()
    assert co_data["amount"] == "50000.00"
    assert co_data["account_number"] == event_data["subwallet_account_number"]

    # Friend confirms payment -> credits event sub-wallet (+50,000) and issues QR ticket
    pub_confirm = api.post(f"/api/v1/events/public/checkout/{co_data['checkout_code']}/confirm")
    assert pub_confirm.status_code == 200
    guest_ticket = pub_confirm.json()["tickets"][0]
    assert guest_ticket["tier_name"] == "Exclusive"

    # Before withdraw: Alice 7,300; Bob main wallet 0.00; Event Sub-Wallet holds 80,000.00
    alice_after = api.get("/api/v1/accounts/me", headers=alice_headers).json()
    bob_before_withdraw = api.get("/api/v1/accounts/me", headers=bob_headers).json()
    ev_detail = api.get(f"/api/v1/events/{event_data['id']}", headers=bob_headers).json()
    assert alice_after["balance"] == "7300.00"
    assert bob_before_withdraw["balance"] == "0.00"
    assert ev_detail["subwallet_balance"] == "80000.00"

    # Bob withdraws from Event Sub-Wallet -> moves ₦80,000.00 into Bob's real main wallet!
    wd = api.post(
        f"/api/v1/events/{event_data['id']}/withdraw",
        headers={**bob_headers, "Idempotency-Key": str(uuid4())},
    )
    assert wd.status_code == 201
    assert wd.json()["amount"] == "80000.00"
    assert wd.json()["event_subwallet_balance"] == "0.00"
    assert wd.json()["main_wallet_balance"] == "80000.00"

    bob_after = api.get("/api/v1/accounts/me", headers=bob_headers).json()
    assert bob_after["balance"] == "80000.00"

    # Bob checks in both Alice's ticket and the external web guest's ticket; duplicate is rejected
    checkin = api.post(
        f"/api/v1/events/{event_data['id']}/check-in",
        headers=bob_headers,
        json={"ticket_code": tickets[0]["ticket_code"]},
    )
    assert checkin.status_code == 200
    assert checkin.json()["status"] == "CHECKED_IN"
    guest_ci = api.post(
        f"/api/v1/events/{event_data['id']}/check-in",
        headers=bob_headers,
        json={"ticket_code": guest_ticket["ticket_code"]},
    )
    assert guest_ci.status_code == 200
    dup = api.post(
        f"/api/v1/events/{event_data['id']}/check-in",
        headers=bob_headers,
        json={"ticket_code": tickets[0]["ticket_code"]},
    )
    assert dup.status_code == 409

    # Enriched saved beneficiaries directory returns real name & 10-digit account number
    ben_add = api.post(
        "/api/v1/beneficiaries",
        headers=alice_headers,
        json={"recipient_user_id": lookup.json()["user_id"]},
    )
    assert ben_add.status_code == 201
    ben_dir = api.get("/api/v1/accounts/beneficiaries", headers=alice_headers)
    assert ben_dir.status_code == 200
    assert ben_dir.json()[0]["full_name"] == "Bob Adeyemi"
    assert ben_dir.json()[0]["account_number"] == bob_wallet["account_number"]

    # Unified activity feed has funding + bills + tickets for Alice and event payouts for Bob
    alice_feed = api.get("/api/v1/activity", headers=alice_headers).json()["items"]
    bob_feed = api.get("/api/v1/activity", headers=bob_headers).json()["items"]
    assert {i["kind"] for i in alice_feed} >= {"funding", "bill", "ticket"}
    assert any(i["kind"] == "ticket" and i["direction"] == "incoming" for i in bob_feed)
    assert not any("fineract" in (i["subtitle"] + i["title"]).lower() for i in alice_feed)
