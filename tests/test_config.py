import pytest
from pydantic import ValidationError

from app.core.config import Settings


@pytest.mark.parametrize(
    "url",
    ["sqlite:///app.db", "postgresql://localhost/app", "not-a-url", "postgresql+psycopg:///app"],
)
def test_rejects_non_postgres_or_incomplete_database_urls(settings, url):
    with pytest.raises(ValidationError):
        Settings(**{**settings.model_dump(), "database_url": url}, _env_file=None)


@pytest.mark.parametrize("url", ["https://localhost", "redis:///0", "redis://localhost:bad/0"])
def test_rejects_invalid_redis_urls(settings, url):
    with pytest.raises(ValidationError):
        Settings(**{**settings.model_dump(), "redis_url": url}, _env_file=None)


@pytest.mark.parametrize("origin", ["*", "https://*.test", "https://example.com/path", "null"])
def test_rejects_unsafe_cors_origins(settings, origin):
    with pytest.raises(ValidationError):
        Settings(**{**settings.model_dump(), "cors_origins": [origin]}, _env_file=None)


def test_settings_do_not_expose_credentials(settings):
    assert "test-password" not in repr(settings)
    assert "test-password" not in settings.model_dump_json()


def test_transfer_execution_defaults_off_and_is_local_development_only(settings):
    assert settings.transfer_execution_enabled is False
    local = Settings(
        **{
            **settings.model_dump(),
            "environment": "development",
            "transfer_execution_enabled": True,
        },
        _env_file=None,
    )
    assert local.transfer_execution_enabled is True
    with pytest.raises(ValidationError):
        Settings(
            **{
                **settings.model_dump(),
                "environment": "production",
                "transfer_execution_enabled": True,
            },
            _env_file=None,
        )


def test_bad_settings_error_hides_input(settings):
    with pytest.raises(ValidationError) as exc:
        Settings(
            **{**settings.model_dump(), "database_url": "secret-sentinel-not-a-url"}, _env_file=None
        )
    assert "secret-sentinel" not in str(exc.value)


def test_environment_and_dotenv_configuration(tmp_path, monkeypatch):
    monkeypatch.setenv("CREDIFY_ENVIRONMENT", "test")
    env_file = tmp_path / ".env"
    env_file.write_text(
        "CREDIFY_DATABASE_URL=postgresql+psycopg://demo:unused@localhost/credify_test\n"
        "CREDIFY_REDIS_URL=redis://localhost:6379/0\n"
        'CREDIFY_CORS_ORIGINS=["http://localhost:3000"]\n'
        "POSTGRES_PASSWORD=unused-compose-setting\n"
    )
    settings = Settings(_env_file=env_file)
    assert settings.environment == "test"
    assert settings.cors_origins == ["http://localhost:3000"]


def test_missing_configuration_fails_instead_of_using_shared_services(monkeypatch):
    for key in ("CREDIFY_DATABASE_URL", "CREDIFY_REDIS_URL"):
        monkeypatch.delenv(key, raising=False)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)
