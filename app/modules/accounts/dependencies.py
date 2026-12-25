from collections.abc import Iterator
from urllib.parse import urlsplit

from fastapi import Request
from pydantic import ValidationError

from app.core.errors import ApplicationError
from app.integrations.fineract.adapter import CoreBankingAdapter
from app.integrations.fineract.client import FineractClient
from app.integrations.fineract.config import FineractSettings


def get_core_adapter() -> Iterator[CoreBankingAdapter]:
    """Build a request-scoped adapter from the protected backend core settings."""
    try:
        client = FineractClient(FineractSettings())
    except (ValidationError, OSError, ValueError):
        raise ApplicationError(
            "account_unavailable", "Account information is temporarily unavailable.", 503
        ) from None
    try:
        yield CoreBankingAdapter(client)
    finally:
        client.close()


LOCAL_FINERACT_HOSTS = frozenset({"127.0.0.1", "localhost", "::1", "fineract"})


def get_transfer_core_adapter(request: Request) -> Iterator[CoreBankingAdapter]:
    """Allow transfer commands only against the dedicated local demo tenant."""
    if not request.app.state.settings.transfer_execution_enabled:
        raise ApplicationError(
            "transfer_execution_disabled", "Transfer execution is disabled.", 503
        )
    try:
        settings = FineractSettings()
        host = urlsplit(settings.base_url).hostname
        if settings.tenant != "default" or host not in LOCAL_FINERACT_HOSTS:
            raise ValueError("Transfer execution requires the local synthetic tenant")
        client = FineractClient(settings)
    except (ValidationError, OSError, ValueError):
        raise ApplicationError(
            "transfer_execution_disabled", "Transfer execution is unavailable.", 503
        ) from None
    try:
        yield CoreBankingAdapter(client)
    finally:
        client.close()


def get_sandbox_core_adapter(request: Request) -> Iterator[CoreBankingAdapter]:
    """Allow sandbox demo onboarding, funding, bills and ticketing on local Fineract."""
    app_settings = request.app.state.settings
    if not app_settings.demo_sandbox_enabled or app_settings.environment != "development":
        raise ApplicationError("sandbox_disabled", "Local demo sandbox features are disabled.", 503)
    try:
        settings = FineractSettings()
        host = urlsplit(settings.base_url).hostname
        if settings.tenant != "default" or host not in LOCAL_FINERACT_HOSTS:
            raise ValueError("Demo sandbox requires the local synthetic tenant")
        client = FineractClient(settings)
    except (ValidationError, OSError, ValueError):
        raise ApplicationError(
            "core_unavailable", "Core banking service is temporarily unavailable.", 503
        ) from None
    try:
        yield CoreBankingAdapter(client)
    finally:
        client.close()
