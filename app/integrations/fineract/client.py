import json
import re
import ssl
from decimal import Decimal
from typing import Any, Self

import httpx

from app.integrations.fineract.config import FineractSettings
from app.integrations.fineract.errors import (
    CoreAuthenticationError,
    CoreNotFound,
    CoreOutcomeUnknown,
    CoreProtocolError,
    CoreRejected,
    CoreUnavailable,
)


class FineractClient:
    """One HTTP attempt per operation. Financial recovery belongs to the workflow."""

    def __init__(self, settings: FineractSettings, *, transport: httpx.BaseTransport | None = None):
        self.settings = settings
        context = ssl.create_default_context(cafile=settings.ca_cert)
        self.http = httpx.Client(
            base_url=settings.base_url,
            auth=httpx.BasicAuth(
                settings.username.get_secret_value(), settings.password.get_secret_value()
            ),
            headers={"Fineract-Platform-TenantId": settings.tenant, "Accept": "application/json"},
            verify=context,
            timeout=httpx.Timeout(settings.timeout_seconds, connect=3, pool=3),
            limits=httpx.Limits(max_connections=10, max_keepalive_connections=5),
            transport=transport,
            follow_redirects=False,
            trust_env=False,
        )

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def close(self) -> None:
        self.http.close()

    def get(self, path: str, *, params: dict[str, Any] | None = None) -> Any:
        return self._request("GET", path, params=params)

    def command(
        self,
        path: str,
        payload: dict[str, Any],
        *,
        idempotency_key: str,
        params: dict[str, Any] | None = None,
        method: str = "POST",
    ) -> dict[str, Any]:
        if method not in {"POST", "PUT"}:
            raise ValueError("Unsupported core command method")
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,50}", idempotency_key):
            raise ValueError(
                "A safe stable core idempotency key of at most 50 characters is required"
            )
        result = self._request(
            method,
            path,
            params=params,
            json=payload,
            headers={"Idempotency-Key": idempotency_key},
        )
        if not isinstance(result, dict):
            raise CoreOutcomeUnknown()
        return result

    def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        if not re.fullmatch(r"[a-zA-Z0-9_-]+(?:/[a-zA-Z0-9_-]+)*", path):
            raise ValueError("Use a relative core API resource path")
        mutation = method != "GET"
        try:
            with self.http.stream(method, path, **kwargs) as response:
                if response.status_code in {401, 403} and not mutation:
                    raise CoreAuthenticationError()
                if response.status_code == 404 and not mutation:
                    raise CoreNotFound()
                if response.status_code not in {200, 201}:
                    if mutation:
                        if response.status_code in {400, 401, 403, 404, 422}:
                            raise CoreRejected()
                        raise CoreOutcomeUnknown()
                    raise CoreUnavailable()
                body = bytearray()
                for chunk in response.iter_bytes():
                    body.extend(chunk)
                    if len(body) > self.settings.max_response_bytes:
                        raise CoreOutcomeUnknown() if mutation else CoreProtocolError()
                try:
                    return json.loads(
                        body, parse_float=Decimal, parse_constant=self._reject_constant
                    )
                except (ValueError, UnicodeDecodeError):
                    raise CoreOutcomeUnknown() if mutation else CoreProtocolError() from None
        except httpx.HTTPError:
            raise CoreOutcomeUnknown() if mutation else CoreUnavailable() from None

    @staticmethod
    def _reject_constant(value: str) -> None:
        raise ValueError("Nonfinite core JSON number")
