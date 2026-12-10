from pathlib import Path
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class FineractSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="CREDIFY_FINERACT_",
        env_file=".env.fineract",
        extra="ignore",
        hide_input_in_errors=True,
    )

    base_url: str
    tenant: str = Field(min_length=1, max_length=50, pattern=r"^[a-zA-Z0-9_-]+$")
    username: SecretStr
    password: SecretStr
    ca_cert: Path | None = None
    timeout_seconds: float = Field(default=10, ge=1, le=60)
    max_response_bytes: int = Field(default=4 * 1024 * 1024, ge=1024, le=16 * 1024 * 1024)

    @field_validator("base_url")
    @classmethod
    def require_secure_api_base(cls, value: str) -> str:
        url = urlsplit(value)
        if (
            url.scheme != "https"
            or not url.hostname
            or url.username
            or url.password
            or url.query
            or url.fragment
            or not url.path.endswith("/api/v1/")
        ):
            raise ValueError("Fineract base URL must be HTTPS and end in /api/v1/")
        return value

    @field_validator("username", "password")
    @classmethod
    def require_credential(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().strip():
            raise ValueError("Core banking credentials must not be empty")
        return value

    @field_validator("ca_cert")
    @classmethod
    def require_readable_ca(cls, value: Path | None) -> Path | None:
        if value is not None and not value.is_file():
            raise ValueError("Configured core banking CA certificate does not exist")
        return value
