"""Durable, conservative Fineract customer/account onboarding primitives.

Callers expose these through an API only after selecting a demo policy and
operational core configuration. No customer-supplied Fineract IDs are accepted.
"""

from datetime import UTC, date, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ApplicationError
from app.core.tier_policy import DemoTierPolicy
from app.database.models import OutboxEvent
from app.integrations.fineract.adapter import CoreBankingAdapter
from app.integrations.fineract.errors import (
    CoreBankingError,
    CoreNotFound,
    CoreProtocolError,
    CoreRejected,
)
from app.modules.accounts.models import (
    CoreAccountMapping,
    CoreCustomerMapping,
    CoreOnboarding,
)
from app.modules.identity.models import User
from app.modules.tiers.eligibility import current_rule


def _event(session: Session, user_id: UUID, state: str, revision: int) -> None:
    session.add(
        OutboxEvent(
            event_type="account.core_onboarding_changed",
            aggregate_type="user",
            aggregate_id=user_id,
            topic="credify.account.events",
            payload={"state": state, "revision": revision},
        )
    )


def _load_locked(session: Session, user_id: UUID) -> tuple[User, CoreOnboarding | None]:
    if not session.in_transaction():
        raise RuntimeError("Core onboarding mutations require an explicit transaction")
    user = session.scalar(
        select(User)
        .where(User.id == user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if user is None or not user.is_active or user.is_locked:
        raise ApplicationError("onboarding_unavailable", "Account onboarding is unavailable.", 403)
    row = session.scalar(
        select(CoreOnboarding)
        .where(CoreOnboarding.user_id == user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return user, row


def _change_state(
    session: Session, row: CoreOnboarding, state: str, error: str | None = None
) -> None:
    row.state = state
    row.last_error_code = error
    row.revision += 1
    row.updated_at = datetime.now(UTC)
    _event(session, row.user_id, row.state, row.revision)


def begin_onboarding(
    session: Session,
    user_id: UUID,
    *,
    policy: DemoTierPolicy,
    tenant: str,
    office_id: int,
    product_id: int,
    submitted_on: date,
) -> CoreOnboarding:
    """Persist immutable create intent; a duplicate request returns current state."""
    if not policy.enabled or not tenant or not 1 <= len(tenant) <= 50:
        raise ApplicationError(
            "onboarding_unavailable", "Demo account onboarding is disabled.", 503
        )
    if (
        type(office_id) is not int
        or office_id <= 0
        or type(product_id) is not int
        or product_id <= 0
    ):
        raise ApplicationError(
            "onboarding_unavailable", "Demo account configuration is invalid.", 503
        )
    with session.begin():
        user, existing = _load_locked(session, user_id)
        current = current_rule(session, user, policy)
        if current is None:
            raise ApplicationError("tier_ineligible", "Current demo requirements are unmet.", 403)
        if existing is not None:
            if (existing.tenant, existing.office_id, existing.product_id) != (
                tenant,
                office_id,
                product_id,
            ):
                raise ApplicationError(
                    "onboarding_configuration_conflict",
                    "An onboarding request already exists with different configuration.",
                    409,
                )
            return existing
        row = CoreOnboarding(
            user_id=user.id,
            tenant=tenant,
            office_id=office_id,
            product_id=product_id,
            submitted_on=submitted_on,
            state="NEW",
            revision=1,
        )
        session.add(row)
        session.flush()
        _event(session, user.id, row.state, row.revision)
        return row


def _set_state(session: Session, user_id: UUID, state: str, error: str | None = None) -> None:
    with session.begin():
        _, row = _load_locked(session, user_id)
        if row is None:
            raise ApplicationError("not_found", "Onboarding request not found.", 404)
        _change_state(session, row, state, error)


def _map_client(
    session: Session,
    user_id: UUID,
    *,
    tenant: str,
    office_id: int,
    external_id: UUID,
    core_client_id: int,
) -> None:
    with session.begin():
        user, row = _load_locked(session, user_id)
        if row is None or row.tenant != tenant or row.client_external_id != external_id:
            raise ApplicationError("onboarding_conflict", "Onboarding state changed.", 409)
        existing = session.get(CoreCustomerMapping, user_id, populate_existing=True)
        if existing is None:
            session.add(
                CoreCustomerMapping(
                    user_id=user.id,
                    tenant=tenant,
                    core_client_id=core_client_id,
                    external_id=external_id,
                    office_id=office_id,
                )
            )
        elif (existing.tenant, existing.core_client_id, existing.external_id) != (
            tenant,
            core_client_id,
            external_id,
        ):
            raise ApplicationError("onboarding_conflict", "Core customer mapping conflicts.", 409)
        _change_state(session, row, "CLIENT_MAPPED")


def _validate_client(
    adapter: CoreBankingAdapter, client_id: int, external_id: UUID, office_id: int
) -> None:
    data = adapter.get_client(client_id)
    if (
        data.get("externalId") != str(external_id)
        or data.get("officeId") != office_id
        or data.get("active") is not True
    ):
        raise CoreProtocolError()


def _validate_account(
    adapter: CoreBankingAdapter,
    account_id: int,
    *,
    client_id: int,
    product_id: int,
    external_id: UUID,
) -> None:
    data = adapter.get_account_by_external_id(external_id)
    if (
        data.id != account_id
        or data.client_id != client_id
        or data.external_id != str(external_id)
        or data.product_id != product_id
    ):
        raise CoreProtocolError()


def _map_account(
    session: Session,
    user_id: UUID,
    *,
    tenant: str,
    external_id: UUID,
    core_account_id: int,
    product_id: int,
) -> None:
    with session.begin():
        user, row = _load_locked(session, user_id)
        if row is None or row.tenant != tenant or row.account_external_id != external_id:
            raise ApplicationError("onboarding_conflict", "Onboarding state changed.", 409)
        customer = session.get(CoreCustomerMapping, user_id, populate_existing=True)
        if customer is None:
            raise ApplicationError("onboarding_conflict", "Mapped core customer is missing.", 409)
        account = session.scalar(
            select(CoreAccountMapping)
            .where(
                CoreAccountMapping.user_id == user_id,
                CoreAccountMapping.purpose == "primary_wallet",
            )
            .with_for_update()
        )
        if account is None:
            session.add(
                CoreAccountMapping(
                    user_id=user.id,
                    tenant=tenant,
                    core_client_id=customer.core_client_id,
                    core_account_id=core_account_id,
                    external_id=external_id,
                    product_id=product_id,
                    purpose="primary_wallet",
                    currency="NGN",
                )
            )
        elif (account.tenant, account.core_account_id, account.external_id) != (
            tenant,
            core_account_id,
            external_id,
        ):
            raise ApplicationError("onboarding_conflict", "Core account mapping conflicts.", 409)
        _change_state(session, row, "ACCOUNT_PENDING_APPROVAL")


def advance_onboarding(
    session: Session,
    user_id: UUID,
    *,
    adapter: CoreBankingAdapter,
    policy: DemoTierPolicy,
    first_name: str,
    last_name: str,
) -> CoreOnboarding:
    """Perform at most one create command; uncertain outcomes are never retried."""
    with session.begin():
        user, row = _load_locked(session, user_id)
        if row is None:
            raise ApplicationError("not_found", "Onboarding request not found.", 404)
        if current_rule(session, user, policy) is None:
            raise ApplicationError("tier_ineligible", "Current demo requirements are unmet.", 403)
        snapshot = {
            "state": row.state,
            "tenant": row.tenant,
            "office": row.office_id,
            "product": row.product_id,
            "submitted": row.submitted_on,
            "client_external": row.client_external_id,
            "account_external": row.account_external_id,
            "client_key": row.client_operation_key,
            "account_key": row.account_operation_key,
        }
        if row.state == "NEW":
            _change_state(session, row, "CLIENT_CREATING")
            snapshot["state"] = "CLIENT_CREATING"
        elif row.state not in {
            "CLIENT_MAPPED",
            "ACCOUNT_PENDING_APPROVAL",
            "ACCOUNT_APPROVING",
            "ACCOUNT_ACTIVATING",
        }:
            return row

    if snapshot["state"] == "CLIENT_CREATING":
        try:
            client_id = adapter.create_client(
                external_id=snapshot["client_external"],
                office_id=snapshot["office"],
                first_name=first_name,
                last_name=last_name,
                activation_date=snapshot["submitted"],
                operation_key=snapshot["client_key"],
            )
            _validate_client(adapter, client_id, snapshot["client_external"], snapshot["office"])
        except CoreRejected:
            _set_state(session, user_id, "MANUAL_REVIEW", "core_command_rejected")
            return session.get(CoreOnboarding, user_id)
        except CoreBankingError as error:
            _set_state(session, user_id, "CLIENT_UNKNOWN", error.code)
            return session.get(CoreOnboarding, user_id)
        _map_client(
            session,
            user_id,
            tenant=snapshot["tenant"],
            office_id=snapshot["office"],
            external_id=snapshot["client_external"],
            core_client_id=client_id,
        )
        return session.get(CoreOnboarding, user_id)

    if snapshot["state"] == "CLIENT_MAPPED":
        with session.begin():
            user, row = _load_locked(session, user_id)
            if row is None or row.state != "CLIENT_MAPPED":
                return row
            customer = session.get(CoreCustomerMapping, user_id, populate_existing=True)
            if customer is None:
                _change_state(session, row, "MANUAL_REVIEW", "mapping_missing")
                return row
            account_values = {
                "state": "ACCOUNT_CREATING",
                "tenant": row.tenant,
                "product": row.product_id,
                "submitted": row.submitted_on,
                "account_external": row.account_external_id,
                "account_key": row.account_operation_key,
                "client_id": customer.core_client_id,
            }
            _change_state(session, row, "ACCOUNT_CREATING")
        try:
            account_id = adapter.create_savings_account(
                external_id=account_values["account_external"],
                client_id=account_values["client_id"],
                product_id=account_values["product"],
                submitted_on=account_values["submitted"],
                operation_key=account_values["account_key"],
            )
            _validate_account(
                adapter,
                account_id,
                client_id=account_values["client_id"],
                product_id=account_values["product"],
                external_id=account_values["account_external"],
            )
        except CoreRejected:
            _set_state(session, user_id, "MANUAL_REVIEW", "core_command_rejected")
            return session.get(CoreOnboarding, user_id)
        except CoreBankingError as error:
            _set_state(session, user_id, "ACCOUNT_UNKNOWN", error.code)
            return session.get(CoreOnboarding, user_id)
        _map_account(
            session,
            user_id,
            tenant=account_values["tenant"],
            external_id=account_values["account_external"],
            core_account_id=account_id,
            product_id=account_values["product"],
        )
        return session.get(CoreOnboarding, user_id)

    if snapshot["state"] == "ACCOUNT_PENDING_APPROVAL":
        with session.begin():
            _, row = _load_locked(session, user_id)
            if row is None or row.state != "ACCOUNT_PENDING_APPROVAL":
                return row
            account = session.scalar(
                select(CoreAccountMapping).where(CoreAccountMapping.user_id == user_id)
            )
            if account is None:
                _change_state(session, row, "MANUAL_REVIEW", "mapping_missing")
                return row
            account_id = account.core_account_id
            operation_key = row.approve_operation_key
            on_date = row.submitted_on
            _change_state(session, row, "ACCOUNT_APPROVING")
        try:
            adapter.approve_account(account_id, on_date, operation_key)
        except CoreRejected as error:
            _set_state(session, user_id, "MANUAL_REVIEW", error.code)
            return session.get(CoreOnboarding, user_id)
        except CoreBankingError as error:
            _set_state(session, user_id, "ACCOUNT_APPROVAL_UNKNOWN", error.code)
            return session.get(CoreOnboarding, user_id)
        _set_state(session, user_id, "ACCOUNT_ACTIVATING")
        return session.get(CoreOnboarding, user_id)

    if snapshot["state"] == "ACCOUNT_ACTIVATING":
        with session.begin():
            _, row = _load_locked(session, user_id)
            if row is None or row.state != "ACCOUNT_ACTIVATING":
                return row
            account = session.scalar(
                select(CoreAccountMapping).where(CoreAccountMapping.user_id == user_id)
            )
            if account is None:
                _change_state(session, row, "MANUAL_REVIEW", "mapping_missing")
                return row
            account_id = account.core_account_id
            operation_key = row.activate_operation_key
            on_date = row.submitted_on
        try:
            adapter.activate_account(account_id, on_date, operation_key)
            live = adapter.get_account(account_id)
            if live.status.active is not True:
                raise CoreProtocolError()
        except CoreRejected as error:
            _set_state(session, user_id, "MANUAL_REVIEW", error.code)
            return session.get(CoreOnboarding, user_id)
        except CoreBankingError as error:
            _set_state(session, user_id, "ACCOUNT_ACTIVATION_UNKNOWN", error.code)
            return session.get(CoreOnboarding, user_id)
        _set_state(session, user_id, "READY")
        return session.get(CoreOnboarding, user_id)

    return session.get(CoreOnboarding, user_id)


def recover_onboarding(
    session: Session,
    user_id: UUID,
    *,
    adapter: CoreBankingAdapter,
    policy: DemoTierPolicy,
) -> CoreOnboarding:
    """Read exact external-ID records after uncertainty; never issue a new POST."""
    with session.begin():
        user, row = _load_locked(session, user_id)
        if row is None:
            raise ApplicationError("not_found", "Onboarding request not found.", 404)
        if current_rule(session, user, policy) is None:
            raise ApplicationError("tier_ineligible", "Current demo requirements are unmet.", 403)
        state = row.state
        values = {
            "tenant": row.tenant,
            "office": row.office_id,
            "product": row.product_id,
            "client_external": row.client_external_id,
            "account_external": row.account_external_id,
            "client_id": None,
            "submitted": row.submitted_on,
        }
        if state in {"CLIENT_CREATING", "CLIENT_UNKNOWN"}:
            action = "client"
        elif state in {"ACCOUNT_CREATING", "ACCOUNT_UNKNOWN"}:
            action = "account"
            mapping = session.get(CoreCustomerMapping, user_id)
            if mapping is None:
                _change_state(session, row, "MANUAL_REVIEW", "mapping_missing")
                return row
            values["client_id"] = mapping.core_client_id
        elif state in {
            "ACCOUNT_APPROVING",
            "ACCOUNT_APPROVAL_UNKNOWN",
            "ACCOUNT_ACTIVATING",
            "ACCOUNT_ACTIVATION_UNKNOWN",
        }:
            account_mapping = session.scalar(
                select(CoreAccountMapping).where(CoreAccountMapping.user_id == user_id)
            )
            if account_mapping is None:
                _change_state(session, row, "MANUAL_REVIEW", "mapping_missing")
                return row
            account_id = account_mapping.core_account_id
            values["account_id"] = account_id
            action = "account_lifecycle"
        else:
            return row

    try:
        if action == "client":
            client = adapter.get_client_by_external_id(values["client_external"])
            client_id = client["id"]
            _validate_client(adapter, client_id, values["client_external"], values["office"])
            _map_client(
                session,
                user_id,
                tenant=values["tenant"],
                office_id=values["office"],
                external_id=values["client_external"],
                core_client_id=client_id,
            )
        else:
            account = adapter.get_account_by_external_id(values["account_external"])
            _validate_account(
                adapter,
                account.id,
                client_id=values["client_id"],
                product_id=values["product"],
                external_id=values["account_external"],
            )
            _map_account(
                session,
                user_id,
                tenant=values["tenant"],
                external_id=values["account_external"],
                core_account_id=account.id,
                product_id=values["product"],
            )
        if action == "account_lifecycle":
            live = adapter.get_account(values["account_id"])
            if live.status.active:
                _set_state(session, user_id, "READY")
            else:
                _set_state(session, user_id, "MANUAL_REVIEW", "core_status_not_recoverable")
    except CoreNotFound:
        _set_state(session, user_id, "MANUAL_REVIEW", "unknown_create_not_found")
    except CoreBankingError as error:
        _set_state(session, user_id, "MANUAL_REVIEW", error.code)
    except CoreProtocolError:
        _set_state(session, user_id, "MANUAL_REVIEW", "core_record_mismatch")
    return session.get(CoreOnboarding, user_id)
