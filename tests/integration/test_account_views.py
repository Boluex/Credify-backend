from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.integrations.fineract.adapter import SavingsAccount
from app.integrations.fineract.errors import CoreNotFound
from app.modules.accounts.dependencies import get_core_adapter
from app.modules.accounts.models import CoreAccountMapping, CoreCustomerMapping
from app.modules.identity.models import User

pytestmark = pytest.mark.integration


class FakeCoreAdapter:
    def __init__(
        self, *, balance="1234.50", error=None, client_id=4101, product_id=12, external_id=None
    ):
        self.balance = balance
        self.error = error
        self.client_id = client_id
        self.product_id = product_id
        self.external_id = external_id or uuid4()
        self.requested_ids = []

    def get_account(self, account_id):
        self.requested_ids.append(account_id)
        if self.error:
            raise self.error
        return SavingsAccount.model_validate(
            {
                "id": account_id,
                "clientId": self.client_id,
                "savingsProductId": self.product_id,
                "externalId": str(self.external_id),
                "currency": {"code": "NGN", "decimalPlaces": 2},
                "status": {"active": True},
                "summary": {"accountBalance": self.balance},
            }
        )


@pytest.fixture
def mapped_user(identity_api):
    api, payload, engine, _ = identity_api
    assert api.post("/api/v1/auth/register", json=payload).status_code == 201
    with Session(engine) as session:
        user = session.scalar(select(User).where(User.contact == payload["contact"]))
        assert user is not None
        user_id = user.id
    external_id = uuid4()
    with Session(engine) as session, session.begin():
        session.add(
            CoreCustomerMapping(
                user_id=user_id,
                tenant="synthetic-tenant",
                core_client_id=4101,
                external_id=uuid4(),
                office_id=7,
            )
        )
        session.flush()
        session.add(
            CoreAccountMapping(
                user_id=user_id,
                tenant="synthetic-tenant",
                core_client_id=4101,
                core_account_id=8201,
                external_id=external_id,
                product_id=12,
                purpose="primary_wallet",
                currency="NGN",
            )
        )
    return user_id, engine, external_id


def login(api, payload, *, already_registered=False):
    if not already_registered:
        assert api.post("/api/v1/auth/register", json=payload).status_code == 201
    response = api.post(
        "/api/v1/auth/login",
        json={"contact": payload["contact"], "password": payload["password"]},
    )
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_wallet_view_uses_only_authenticated_users_owned_core_mapping(identity_api, mapped_user):
    api, payload, _, _ = identity_api
    _, _, external_id = mapped_user
    headers = login(api, payload, already_registered=True)
    fake = FakeCoreAdapter(external_id=external_id)
    api.app.dependency_overrides[get_core_adapter] = lambda: fake
    response = api.get(f"/api/v1/accounts/me?user_id={uuid4()}", headers=headers)
    assert response.status_code == 200
    assert response.json() == {
        "purpose": "primary_wallet",
        "is_active": True,
        "currency": "NGN",
        "balance": "1234.50",
    }
    assert fake.requested_ids == [8201]


def test_wallet_view_without_owned_mapping_is_not_found(identity_api):
    api, payload, _, _ = identity_api
    headers = login(api, payload)
    fake = FakeCoreAdapter()
    api.app.dependency_overrides[get_core_adapter] = lambda: fake
    response = api.get("/api/v1/accounts/me", headers=headers)
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "account_not_found"
    assert fake.requested_ids == []


def test_wallet_view_requires_authentication(identity_api):
    api, _, _, _ = identity_api
    fake = FakeCoreAdapter()
    api.app.dependency_overrides[get_core_adapter] = lambda: fake
    response = api.get("/api/v1/accounts/me")
    assert response.status_code == 401
    assert fake.requested_ids == []


def test_core_failure_is_safe_unavailable_and_never_a_zero_balance(identity_api, mapped_user):
    api, payload, _, _ = identity_api
    headers = login(api, payload, already_registered=True)
    fake = FakeCoreAdapter(error=CoreNotFound())
    api.app.dependency_overrides[get_core_adapter] = lambda: fake
    response = api.get("/api/v1/accounts/me", headers=headers)
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "account_unavailable"
    assert "core_resource_not_found" not in response.text
    assert "balance" not in response.json()


def test_core_owner_or_product_mismatch_fails_closed(identity_api, mapped_user):
    api, payload, _, _ = identity_api
    headers = login(api, payload, already_registered=True)
    fake = FakeCoreAdapter(client_id=9999)
    api.app.dependency_overrides[get_core_adapter] = lambda: fake
    response = api.get("/api/v1/accounts/me", headers=headers)
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "account_unavailable"
