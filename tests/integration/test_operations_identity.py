from uuid import UUID, uuid4

import pytest
from alembic import command
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.errors import ApplicationError
from app.database.models import OutboxEvent
from app.modules.beneficiaries.models import Beneficiary
from app.modules.identity.administration import change_demo_admin_role
from app.modules.identity.models import (
    AuthSession,
    OperationsAccessAudit,
    OperationsGrant,
    OperationsGrantAudit,
    User,
)
from app.modules.identity.operations import change_operations_grant

pytestmark = pytest.mark.integration


def _register_and_login(api, payload):
    created = api.post("/api/v1/auth/register", json=payload)
    assert created.status_code == 201
    logged_in = api.post(
        "/api/v1/auth/login",
        json={"contact": payload["contact"], "password": payload["password"]},
    )
    assert logged_in.status_code == 200
    return UUID(created.json()["id"]), logged_in.json()


def _headers(pair):
    return {"Authorization": f"Bearer {pair['access_token']}"}


def test_operations_grant_requires_new_login_and_is_separate_from_admin(identity_api):
    api, payload, engine, _ = identity_api
    user_id, old_login = _register_and_login(api, payload)
    route = "/api/v1/operations/transfers/cases"
    assert api.get(route, headers=_headers(old_login)).status_code == 403

    with Session(engine) as session:
        assert change_operations_grant(session, user_id, duty="case_maker") is True
    assert api.get(route, headers=_headers(old_login)).status_code == 401
    _, new_login = _register_and_login_existing(api, payload, user_id)
    assert new_login["user"]["role"] == "operations"
    listed = api.get(route, headers=_headers(new_login))
    assert listed.status_code == 200
    assert listed.json() == []
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(OperationsAccessAudit)) == 1
        assert (
            session.scalar(select(OperationsGrant).where(OperationsGrant.user_id == user_id)).duty
            == "case_maker"
        )
        assert session.scalar(select(func.count()).select_from(OperationsGrantAudit)) == 1
        assert (
            session.scalar(
                select(func.count())
                .select_from(OutboxEvent)
                .where(OutboxEvent.event_type == "security.operations_granted")
            )
            == 1
        )
    with Session(engine) as session, pytest.raises(ApplicationError):
        change_demo_admin_role(session, user_id, grant=True)

    with Session(engine) as session:
        assert change_operations_grant(session, user_id, duty=None) is True
    assert api.get(route, headers=_headers(new_login)).status_code == 401
    _, after_revoke = _register_and_login_existing(api, payload, user_id)
    assert api.get(route, headers=_headers(after_revoke)).status_code == 403
    with Session(engine) as session:
        assert session.get(OperationsGrant, user_id).revoked_at is not None
        assert session.scalar(select(func.count()).select_from(OperationsGrantAudit)) == 2


def _register_and_login_existing(api, payload, user_id):
    response = api.post(
        "/api/v1/auth/login",
        json={"contact": payload["contact"], "password": payload["password"]},
    )
    assert response.status_code == 200
    return user_id, response.json()


def test_admin_cannot_open_operations_queue_without_duty(identity_api):
    api, payload, engine, _ = identity_api
    user_id, _ = _register_and_login(api, payload)
    with engine.begin() as connection:
        connection.execute(update(User).where(User.id == user_id).values(role="admin"))
    _, admin = _register_and_login_existing(api, payload, user_id)
    assert api.get("/api/v1/operations/transfers/cases", headers=_headers(admin)).status_code == 403
    with Session(engine) as session, pytest.raises(ApplicationError):
        change_operations_grant(session, user_id, duty="case_checker")


def test_customer_with_financial_relationship_cannot_become_operations(identity_api):
    api, payload, engine, _ = identity_api
    user_id, login = _register_and_login(api, payload)
    other_payload = {**payload, "contact": f"other-{uuid4().hex}@example.com"}
    other_id, _ = _register_and_login(api, other_payload)
    with Session(engine) as session, session.begin():
        session.add(Beneficiary(owner_user_id=other_id, recipient_user_id=user_id))
    with Session(engine) as session, pytest.raises(ApplicationError):
        change_operations_grant(session, user_id, duty="case_checker")
    with Session(engine) as session:
        assert session.get(User, user_id).role == "customer"
        assert session.get(OperationsGrant, user_id) is None
        assert session.scalar(select(func.count()).select_from(OperationsGrantAudit)) == 0
        assert session.get(AuthSession, UUID(login["session_id"])).revoked_at is None


def test_migration_refuses_to_turn_operations_staff_into_customers(database):
    engine, config = database
    user = User(
        full_name="Synthetic Operator",
        contact=f"operator-{uuid4().hex}@example.com",
        contact_kind="email",
        password_hash="synthetic-unusable-hash",
        role="operations",
    )
    with Session(engine) as session, session.begin():
        session.add(user)
        session.flush()
        user_id = user.id
    with pytest.raises(RuntimeError, match="operations principals"):
        command.downgrade(config, "0011_transfer_receipt_recovery")
    with Session(engine) as session:
        assert session.get(User, user_id).role == "operations"
