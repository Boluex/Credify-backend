import json
from datetime import date
from decimal import Decimal
from uuid import uuid4

import httpx
import pytest
from pydantic import ValidationError

from app.integrations.fineract.adapter import AccountReference, CoreBankingAdapter
from app.integrations.fineract.client import FineractClient
from app.integrations.fineract.config import FineractSettings
from app.integrations.fineract.errors import (
    CoreNotFound,
    CoreOutcomeUnknown,
    CoreProtocolError,
    CoreRejected,
    CoreUnavailable,
)


@pytest.fixture
def core_settings():
    return FineractSettings(
        _env_file=None,
        base_url="https://core.test/fineract-provider/api/v1/",
        tenant="credify",
        username="service",
        password="secret-sentinel",
        ca_cert=None,
    )


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost/api/v1/",
        "https://user:secret@core.test/api/v1/",
        "https://core.test/api/v1/?token=secret",
        "https://core.test/api/v2/",
    ],
)
def test_core_requires_secure_explicit_base(core_settings, url):
    with pytest.raises(ValidationError):
        FineractSettings(**{**core_settings.model_dump(), "base_url": url}, _env_file=None)


def test_core_settings_hide_credentials(core_settings):
    assert "secret-sentinel" not in repr(core_settings)


def test_balance_uses_decimal_and_explicit_core_mapping(core_settings):
    def handler(request):
        assert request.url.path == "/fineract-provider/api/v1/savingsaccounts/17"
        assert request.headers["Fineract-Platform-TenantId"] == "credify"
        return httpx.Response(
            200,
            content=(
                '{"id":17,"clientId":9,"productId":4,"externalId":"demo-account",'
                '"currency":{"code":"NGN","decimalPlaces":2},'
                '"status":{"active":true},"summary":{"accountBalance":100.17}}'
            ),
        )

    with FineractClient(core_settings, transport=httpx.MockTransport(handler)) as client:
        account = CoreBankingAdapter(client).get_account(17)
    assert account.summary.balance == Decimal("100.17")
    assert account.client_id == 9
    assert account.currency.code == "NGN"


@pytest.mark.parametrize("body", ["null", "{}", '{"id":99}', '{"id":17,"summary":{}}'])
def test_malformed_account_data_does_not_become_zero_balance(core_settings, body):
    transport = httpx.MockTransport(lambda request: httpx.Response(200, content=body))
    with FineractClient(core_settings, transport=transport) as client:
        with pytest.raises(CoreProtocolError):
            CoreBankingAdapter(client).get_account(17)


def test_client_recovery_by_external_id_requires_exact_id_and_strict_id_shape(core_settings):
    external_id = uuid4()
    calls = []

    def handler(request):
        calls.append(request)
        assert request.url.path.endswith(f"/clients/external-id/{external_id}")
        return httpx.Response(200, json={"id": 42, "externalId": str(external_id)})

    with FineractClient(core_settings, transport=httpx.MockTransport(handler)) as client:
        result = CoreBankingAdapter(client).get_client_by_external_id(external_id)
    assert result["id"] == 42
    assert len(calls) == 1


@pytest.mark.parametrize(
    "body",
    [
        "null",
        "[]",
        "{}",
        '{"id": 42}',
        '{"id": 42, "externalId": "other"}',
        '{"id": true, "externalId": "00000000-0000-0000-0000-000000000001"}',
        '{"id": 0, "externalId": "00000000-0000-0000-0000-000000000001"}',
    ],
)
def test_client_recovery_rejects_malformed_or_nonmatching_response(core_settings, body):
    external_id = uuid4()
    # Put the requested ID into an otherwise invalid response where applicable.
    body = body.replace("00000000-0000-0000-0000-000000000001", str(external_id))
    transport = httpx.MockTransport(lambda request: httpx.Response(200, content=body))
    with FineractClient(core_settings, transport=transport) as client:
        with pytest.raises(CoreProtocolError):
            CoreBankingAdapter(client).get_client_by_external_id(external_id)


def test_savings_recovery_by_external_id_validates_external_id_and_account(core_settings):
    external_id = uuid4()
    calls = []

    def handler(request):
        calls.append(request)
        assert request.url.path.endswith(f"/savingsaccounts/external-id/{external_id}")
        return httpx.Response(
            200,
            json={
                "id": 33,
                "clientId": 9,
                "productId": 4,
                "externalId": str(external_id),
                "currency": {"code": "NGN", "decimalPlaces": 2},
                "status": {"active": False},
                "summary": {"accountBalance": 0},
            },
        )

    with FineractClient(core_settings, transport=httpx.MockTransport(handler)) as client:
        result = CoreBankingAdapter(client).get_account_by_external_id(external_id)
    assert result.id == 33
    assert result.client_id == 9
    assert result.status.active is False
    assert result.summary.balance == Decimal("0")
    assert len(calls) == 1


@pytest.mark.parametrize(
    "body",
    [
        None,
        [],
        {},
        {
            "id": 33,
            "clientId": 9,
            "productId": 4,
            "externalId": "wrong",
            "currency": {"code": "NGN", "decimalPlaces": 2},
            "status": {"active": True},
            "summary": {"accountBalance": 0},
        },
        {
            "id": True,
            "clientId": 9,
            "externalId": "00000000-0000-0000-0000-000000000001",
            "currency": {"code": "NGN", "decimalPlaces": 2},
            "status": {"active": True},
            "summary": {"accountBalance": 0},
        },
        {
            "id": 33,
            "clientId": 9,
            "productId": 4,
            "externalId": "00000000-0000-0000-0000-000000000001",
            "currency": {"code": "NGN", "decimalPlaces": 2},
            "status": {"active": True},
            "summary": {},
        },
    ],
)
def test_savings_recovery_rejects_malformed_or_nonmatching_response(core_settings, body):
    external_id = uuid4()
    if isinstance(body, dict) and body.get("externalId") == "00000000-0000-0000-0000-000000000001":
        body["externalId"] = str(external_id)
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=body))
    with FineractClient(core_settings, transport=transport) as client:
        with pytest.raises(CoreProtocolError):
            CoreBankingAdapter(client).get_account_by_external_id(external_id)


@pytest.mark.parametrize("path", ["clients/external-id/", "savingsaccounts/external-id/"])
def test_external_id_lookup_propagates_core_not_found(core_settings, path):
    external_id = uuid4()
    transport = httpx.MockTransport(lambda request: httpx.Response(404))
    with FineractClient(core_settings, transport=transport) as client:
        adapter = CoreBankingAdapter(client)
        with pytest.raises(CoreNotFound):
            if path.startswith("clients"):
                adapter.get_client_by_external_id(external_id)
            else:
                adapter.get_account_by_external_id(external_id)


def transfer(adapter, **overrides):
    values = {
        "sender": AccountReference(1, 9, 17),
        "recipient": AccountReference(1, 10, 18),
        "amount": Decimal("10.25"),
        "currency": "NGN",
        "on_date": date(2026, 12, 6),
        "transfer_id": uuid4(),
        "operation_key": uuid4(),
    }
    return adapter.submit_transfer(**{**values, **overrides})


def test_transfer_serialization_and_detail_vs_transaction_ids(core_settings):
    calls = []
    operation_key, transfer_id = uuid4(), uuid4()

    def handler(request):
        calls.append(request)
        if request.method == "POST":
            payload = json.loads(request.content)
            assert payload["transferAmount"] == "10.25"
            assert payload["fromAccountType"] == payload["toAccountType"] == "2"
            assert payload["transferDescription"] == f"credify:{transfer_id}"
            assert request.headers["Idempotency-Key"] == str(operation_key)
            return httpx.Response(200, json={"resourceId": 44, "commandId": 77})
        assert request.url.path.endswith("/accounttransfers")
        assert request.url.params["accountDetailId"] == "44"
        return httpx.Response(200, json={"totalFilteredRecords": 1, "pageItems": [{"id": 96}]})

    with FineractClient(core_settings, transport=httpx.MockTransport(handler)) as client:
        adapter = CoreBankingAdapter(client)
        receipt = transfer(adapter, operation_key=operation_key, transfer_id=transfer_id)
        rows = adapter.get_transfer_transactions(receipt.detail_id)
    assert receipt.detail_id == 44
    assert receipt.command_id == 77
    assert rows == [{"id": 96}]
    assert len(calls) == 2


@pytest.mark.parametrize(
    "amount",
    [
        10.25,
        Decimal("0"),
        Decimal("-1"),
        Decimal("0.001"),
        Decimal("NaN"),
        Decimal("Infinity"),
        Decimal("1000000000000.00"),
    ],
)
def test_invalid_money_is_rejected_before_network(core_settings, amount):
    def handler(request):
        pytest.fail("Invalid money must never reach the core")

    with FineractClient(core_settings, transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ValueError):
            transfer(CoreBankingAdapter(client), amount=amount)


@pytest.mark.parametrize(
    "overrides",
    [
        {"currency": "USD"},
        {"recipient": AccountReference(1, 9, 17)},
    ],
)
def test_unsupported_transfer_is_rejected_before_network(core_settings, overrides):
    def handler(request):
        pytest.fail("Invalid transfer must not reach the core")

    with FineractClient(core_settings, transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ValueError):
            transfer(CoreBankingAdapter(client), **overrides)


@pytest.mark.parametrize("error", [httpx.ReadTimeout, httpx.WriteError, httpx.ConnectError])
def test_post_transport_failure_is_unknown_and_never_retried(core_settings, error):
    calls = []

    def handler(request):
        calls.append(request)
        raise error("secret-upstream-sentinel", request=request)

    with FineractClient(core_settings, transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(CoreOutcomeUnknown) as exc:
            transfer(CoreBankingAdapter(client))
    assert len(calls) == 1
    assert "secret-upstream-sentinel" not in str(exc.value)


@pytest.mark.parametrize("status", [202, 301, 409, 429, 500, 502, 503])
def test_uncertain_status_never_becomes_definitive_failure_or_success(core_settings, status):
    transport = httpx.MockTransport(
        lambda request: httpx.Response(status, json={"private": "data"})
    )
    with FineractClient(core_settings, transport=transport) as client:
        with pytest.raises(CoreOutcomeUnknown):
            transfer(CoreBankingAdapter(client))


@pytest.mark.parametrize("status", [400, 401, 403, 404, 422])
def test_definite_post_rejection_omits_raw_upstream_body(core_settings, status):
    transport = httpx.MockTransport(lambda request: httpx.Response(status, text="private-sentinel"))
    with FineractClient(core_settings, transport=transport) as client:
        with pytest.raises(CoreRejected) as exc:
            transfer(CoreBankingAdapter(client))
    assert "private-sentinel" not in str(exc.value)


@pytest.mark.parametrize(
    "body", ["not-json", "null", "[]", "{}", '{"resourceId":true}', '{"resourceId":0}']
)
def test_bad_command_response_leaves_outcome_unknown(core_settings, body):
    transport = httpx.MockTransport(lambda request: httpx.Response(200, content=body))
    with FineractClient(core_settings, transport=transport) as client:
        with pytest.raises(CoreOutcomeUnknown):
            transfer(CoreBankingAdapter(client))


def test_core_response_limit_applies_to_mutations(core_settings):
    core_settings.max_response_bytes = 1024
    transport = httpx.MockTransport(lambda request: httpx.Response(200, content=" " * 1025))
    with FineractClient(core_settings, transport=transport) as client:
        with pytest.raises(CoreOutcomeUnknown):
            transfer(CoreBankingAdapter(client))


@pytest.mark.parametrize("body", ["NaN", "Infinity", "-Infinity"])
def test_nonfinite_json_is_rejected(core_settings, body):
    transport = httpx.MockTransport(lambda request: httpx.Response(200, content=body))
    with FineractClient(core_settings, transport=transport) as client:
        with pytest.raises(CoreProtocolError):
            client.get("offices")


def test_get_not_found_is_distinct_from_unavailable(core_settings):
    for status, error in [(404, CoreNotFound), (503, CoreUnavailable)]:
        transport = httpx.MockTransport(lambda request, code=status: httpx.Response(code))
        with FineractClient(core_settings, transport=transport) as client:
            with pytest.raises(error):
                client.get("clients/99")


@pytest.mark.parametrize(
    "path", ["https://evil.test", "/clients", "../clients", "clients?secret=x"]
)
def test_client_rejects_base_url_override_or_query_in_path(core_settings, path):
    with FineractClient(core_settings) as client:
        with pytest.raises(ValueError):
            client.get(path)


def test_deposit_and_withdraw_serialize_payment_type_and_command(core_settings):
    seen = []

    def handler(request):
        seen.append((request.url.path, dict(request.url.params), json.loads(request.content)))
        return httpx.Response(200, json={"resourceId": 55})

    with FineractClient(core_settings, transport=httpx.MockTransport(handler)) as client:
        adapter = CoreBankingAdapter(client)
        dep_id = adapter.deposit(
            account_id=9,
            amount=Decimal("2500.00"),
            on_date=date(2026, 12, 25),
            operation_key=uuid4(),
            payment_type_id=4,
        )
        wd_id = adapter.withdraw(
            account_id=9,
            amount=Decimal("500.50"),
            on_date=date(2026, 12, 25),
            operation_key=uuid4(),
            payment_type_id=4,
        )

    assert dep_id == 55
    assert wd_id == 55
    assert seen[0][1]["command"] == "deposit"
    assert seen[0][2]["paymentTypeId"] == 4
    assert seen[0][2]["transactionAmount"] == "2500.00"
    assert seen[1][1]["command"] == "withdrawal"
    assert seen[1][2]["paymentTypeId"] == 4
    assert seen[1][2]["transactionAmount"] == "500.50"
