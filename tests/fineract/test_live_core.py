import json
import os
import ssl
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

import httpx
import pytest

from app.integrations.fineract.adapter import AccountReference, CoreBankingAdapter
from app.integrations.fineract.client import FineractClient
from app.integrations.fineract.config import FineractSettings
from app.integrations.fineract.errors import CoreNotFound, CoreOutcomeUnknown, CoreRejected

pytestmark = pytest.mark.fineract
ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def live_core():
    if os.environ.get("CREDIFY_RUN_FINERACT_TESTS") != "1":
        pytest.skip(
            "Explicitly opt in with scripts/test_fineract.py against the synthetic local core"
        )
    settings = FineractSettings()
    if (
        settings.base_url != "https://127.0.0.1:58443/fineract-provider/api/v1/"
        or settings.tenant != "default"
    ):
        pytest.fail("Live core tests are restricted to Credify's dedicated loopback runtime")
    state = json.loads((ROOT / ".local/fineract/demo.json").read_text())
    with FineractClient(settings) as client:
        yield client, CoreBankingAdapter(client), state


def balances(adapter, state):
    return tuple(
        adapter.get_account(state[label]["account_id"]).summary.balance
        for label in ("sender", "recipient")
    )


def plan_transfer(state, amount):
    transfer_id, operation_key = uuid4(), uuid4()
    values = {
        "sender": AccountReference(**state["sender"]),
        "recipient": AccountReference(**state["recipient"]),
        "amount": amount,
        "currency": "NGN",
        "on_date": datetime.now(ZoneInfo("Africa/Lagos")).date(),
        "transfer_id": transfer_id,
        "operation_key": operation_key,
    }
    directory = ROOT / ".local/fineract/test-runs"
    directory.mkdir(exist_ok=True, mode=0o700)
    journal = directory / f"{transfer_id}.json"
    journal.write_text(
        json.dumps(
            {
                "transfer_id": str(transfer_id),
                "operation_key": str(operation_key),
                "sender": state["sender"],
                "recipient": state["recipient"],
                "amount": str(amount),
                "currency": "NGN",
                "on_date": values["on_date"].isoformat(),
                "state": "prepared",
            },
            indent=2,
        )
    )
    journal.chmod(0o600)
    return values, journal


def record(journal, **fields):
    data = json.loads(journal.read_text())
    data.update(fields)
    journal.write_text(json.dumps(data, indent=2))


def test_real_account_balances_and_currency(live_core):
    _, adapter, state = live_core
    for label in ("sender", "recipient"):
        account = adapter.get_account(state[label]["account_id"])
        assert account.status.active
        assert account.client_id == state[label]["client_id"]
        assert account.currency.code == "NGN"
        assert account.currency.decimal_places == 2
        assert account.summary.balance.is_finite()


def test_real_customer_and_savings_lifecycle_through_adapter(live_core):
    _, adapter, state = live_core
    today = datetime.now(ZoneInfo("Africa/Lagos")).date()
    client_external_id = uuid4()
    client_id = adapter.create_client(
        external_id=client_external_id,
        office_id=state["sender"]["office_id"],
        first_name="CredifyDemo",
        last_name="AdapterTest",
        activation_date=today,
        operation_key=uuid4(),
    )
    assert adapter.get_client(client_id)["id"] == client_id
    assert adapter.get_client_by_external_id(client_external_id)["id"] == client_id
    account_external_id = uuid4()
    account_id = adapter.create_savings_account(
        external_id=account_external_id,
        client_id=client_id,
        product_id=state["product_id"],
        submitted_on=today,
        operation_key=uuid4(),
    )
    adapter.approve_account(account_id, today, uuid4())
    adapter.activate_account(account_id, today, uuid4())
    assert adapter.get_account_by_external_id(account_external_id).id == account_id
    account = adapter.get_account(account_id)
    assert account.status.active
    assert account.summary.balance == Decimal("0")


def test_real_internal_transfer_and_same_key_duplicate(live_core):
    _, adapter, state = live_core
    before = balances(adapter, state)
    values, journal = plan_transfer(state, Decimal("10.25"))
    receipt = adapter.submit_transfer(**values)
    record(
        journal,
        state="observed_success",
        detail_id=receipt.detail_id,
        command_id=receipt.command_id,
    )
    after = balances(adapter, state)
    assert after == (before[0] - Decimal("10.25"), before[1] + Decimal("10.25"))
    duplicate = adapter.submit_transfer(**values)
    assert duplicate.detail_id == receipt.detail_id
    assert balances(adapter, state) == after
    rows = adapter.get_transfer_transactions(receipt.detail_id)
    assert len(rows) == 1
    assert rows[0]["transferAmount"] == Decimal("10.25")
    assert rows[0]["fromAccount"]["id"] == state["sender"]["account_id"]
    assert rows[0]["toAccount"]["id"] == state["recipient"]["account_id"]


def test_real_insufficient_funds_is_rejected_without_movement(live_core):
    _, adapter, state = live_core
    before = balances(adapter, state)
    values, journal = plan_transfer(state, Decimal("999999999999.99"))
    with pytest.raises(CoreRejected):
        adapter.submit_transfer(**values)
    record(journal, state="observed_rejection")
    assert balances(adapter, state) == before


def test_live_core_key_does_not_validate_changed_payload(live_core):
    _, adapter, state = live_core
    values, journal = plan_transfer(state, Decimal("2.30"))
    receipt = adapter.submit_transfer(**values)
    record(journal, state="observed_success", detail_id=receipt.detail_id)
    after = balances(adapter, state)
    cached = adapter.submit_transfer(**{**values, "amount": Decimal("12.30")})
    assert cached.detail_id == receipt.detail_id
    assert balances(adapter, state) == after
    # Credify must reject changed payloads itself; the core returns the old result.


def test_real_commit_then_simulated_lost_response_never_retries(live_core):
    real_client, adapter, state = live_core
    before = balances(adapter, state)
    values, journal = plan_transfer(state, Decimal("1.17"))
    observed = []

    def lost_response(request):
        response = real_client.http.send(request)
        try:
            assert response.status_code == 200
            observed.append(response.json()["resourceId"])
            record(journal, state="core_committed_response_lost", detail_id=observed[0])
        finally:
            response.close()
        raise httpx.ReadTimeout("Simulated lost response after real core commit", request=request)

    with FineractClient(
        real_client.settings, transport=httpx.MockTransport(lost_response)
    ) as client:
        with pytest.raises(CoreOutcomeUnknown):
            CoreBankingAdapter(client).submit_transfer(**values)
    assert len(observed) == 1
    after_commit = (before[0] - Decimal("1.17"), before[1] + Decimal("1.17"))
    assert balances(adapter, state) == after_commit

    # The exact persisted request and operation key must recover the cached
    # receipt without creating a second financial transfer.
    recovered = adapter.submit_transfer(**values)
    assert recovered.detail_id == observed[0]
    assert balances(adapter, state) == after_commit
    rows = adapter.get_transfer_transactions(recovered.detail_id)
    assert len(rows) == 1
    assert rows[0]["transferAmount"] == Decimal("1.17")


def test_real_missing_core_resource(live_core):
    _, adapter, _ = live_core
    with pytest.raises(CoreNotFound):
        adapter.get_account(9223372036854775806)


def test_live_server_certificate_is_not_accepted_without_trust(live_core):
    client, _, _ = live_core
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    with httpx.Client(verify=context, timeout=3, trust_env=False) as untrusted:
        with pytest.raises(httpx.ConnectError):
            untrusted.get(client.settings.base_url.split("/api/v1/")[0] + "/actuator/health")
