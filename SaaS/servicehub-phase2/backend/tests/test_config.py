import pytest
from pydantic import ValidationError

from app.core.config import Settings


def test_cors_origins_are_split_and_trimmed():
    settings = Settings(cors_origins="http://a.test, http://b.test ,", _env_file=None)
    assert settings.cors_origin_list == ["http://a.test", "http://b.test"]


def test_production_rejects_default_database_password():
    with pytest.raises(ValidationError):
        Settings(environment="production", _env_file=None)


def test_production_rejects_wildcard_cors():
    with pytest.raises(ValidationError):
        Settings(
            environment="production",
            database_url="postgresql+psycopg://app:a-real-secret@db:5432/app",
            cors_origins="*",
            _env_file=None,
        )


def test_production_accepts_safe_config():
    settings = Settings(
        environment="production",
        database_url="postgresql+psycopg://app:a-real-secret@db:5432/app",
        cors_origins="https://servicehub.example",
        _env_file=None,
    )
    assert settings.is_production
