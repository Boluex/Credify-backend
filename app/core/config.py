from typing import Literal, Self
from urllib.parse import urlsplit

from cryptography.fernet import Fernet
from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

from app.core.tier_policy import DemoTierPolicy


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="CREDIFY_",
        env_file=".env",
        extra="ignore",
        hide_input_in_errors=True,
    )

    environment: Literal["development", "test", "production"] = "development"
    database_url: SecretStr
    redis_url: SecretStr
    cors_origins: list[str] = Field(default_factory=list)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    dependency_timeout_seconds: int = Field(default=2, ge=1, le=10)
    auth_access_minutes: int = Field(default=15, ge=1, le=60)
    auth_refresh_days: int = Field(default=7, ge=1, le=30)
    auth_rate_window_seconds: int = Field(default=60, ge=10, le=3600)
    auth_ip_attempts: int = Field(default=30, ge=1, le=1000)
    auth_contact_attempts: int = Field(default=8, ge=1, le=100)
    kyc_enabled: bool = False
    transfer_execution_enabled: bool = False
    demo_sandbox_enabled: bool = False
    fineract_office_id: int = Field(default=1, ge=1)
    fineract_product_id: int = Field(default=1, ge=1)
    fineract_payment_type_id: int = Field(default=1, ge=1)
    public_base_url: str = Field(default="http://127.0.0.1:8000", min_length=8, max_length=200)
    kyc_encryption_keys: list[SecretStr] = Field(default_factory=list, repr=False)
    kyc_retention_days: int = Field(default=7, ge=1, le=30)
    kyc_submission_attempts_per_hour: int = Field(default=5, ge=1, le=50)
    kyc_admin_recent_minutes: int = Field(default=15, ge=1, le=15)
    demo_tier_policy: DemoTierPolicy = Field(default_factory=DemoTierPolicy)

    @field_validator("kyc_encryption_keys")
    @classmethod
    def validate_encryption_keys(cls, values: list[SecretStr]) -> list[SecretStr]:
        for value in values:
            try:
                Fernet(value.get_secret_value().encode("ascii"))
            except (ValueError, UnicodeEncodeError):
                raise ValueError("KYC encryption keys must be valid Fernet keys") from None
        return values

    @model_validator(mode="after")
    def require_kyc_keys_when_enabled(self) -> Self:
        if self.kyc_enabled and not self.kyc_encryption_keys:
            raise ValueError("Configure KYC encryption before enabling demo collection")
        if self.transfer_execution_enabled and self.environment != "development":
            raise ValueError("Transfer execution is restricted to local development")
        if self.demo_sandbox_enabled and self.environment != "development":
            raise ValueError("Demo sandbox mode is restricted to local development")
        return self

    @field_validator("database_url")
    @classmethod
    def require_postgresql(cls, value: SecretStr) -> SecretStr:
        try:
            url = make_url(value.get_secret_value())
        except (ArgumentError, ValueError):
            raise ValueError("A valid PostgreSQL URL is required") from None
        if url.drivername != "postgresql+psycopg" or not url.database or not url.host:
            raise ValueError("Use postgresql+psycopg with an explicit host and database")
        return value

    @field_validator("redis_url")
    @classmethod
    def require_redis(cls, value: SecretStr) -> SecretStr:
        try:
            url = urlsplit(value.get_secret_value())
            port = url.port
        except ValueError:
            raise ValueError("A valid Redis URL is required") from None
        if url.scheme not in {"redis", "rediss"} or not url.hostname or port == 0:
            raise ValueError("Use redis:// or rediss:// with an explicit host")
        return value

    @field_validator("cors_origins")
    @classmethod
    def require_explicit_origins(cls, values: list[str]) -> list[str]:
        for value in values:
            url = urlsplit(value)
            if (
                url.scheme not in {"http", "https"}
                or not url.netloc
                or url.username is not None
                or url.password is not None
                or url.path
                or url.query
                or url.fragment
                or "*" in value
            ):
                raise ValueError("CORS origins must be exact HTTP(S) origins without a path")
        return values
