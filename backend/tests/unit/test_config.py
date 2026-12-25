import pytest
from pydantic import SecretStr

from app.core.config import Settings
from app.core.startup import StartupValidationError, validate_settings

pytestmark = pytest.mark.unit


def make_settings(**overrides: object) -> Settings:
    """不讀取 .env，僅以明確參數建立設定，讓測試不受本機環境影響。"""
    defaults: dict[str, object] = {
        "environment": "test",
        "postgres_password": SecretStr("pw"),
        "admin_api_key": SecretStr("key"),
    }
    return Settings(_env_file=None, **{**defaults, **overrides})  # type: ignore[arg-type]


def test_csv_environment_values_are_split_into_lists(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEFAULT_SYMBOLS", "BTC-USDT-SWAP, ETH-USDT-SWAP ,")
    monkeypatch.setenv("DEFAULT_TIMEFRAMES", "15m,1H")

    settings = Settings(_env_file=None)  # type: ignore[call-arg]

    assert settings.default_symbols == ["BTC-USDT-SWAP", "ETH-USDT-SWAP"]
    assert settings.default_timeframes == ["15m", "1H"]


def test_database_url_is_composed_from_parts() -> None:
    settings = make_settings(
        postgres_host="db.internal", postgres_port=6543, postgres_db="research", postgres_user="u"
    )

    assert settings.database_url == "postgresql+psycopg://u:pw@db.internal:6543/research"


def test_explicit_database_url_takes_precedence() -> None:
    settings = make_settings(DATABASE_URL="postgresql+psycopg://a:b@c:1/d")

    assert settings.database_url == "postgresql+psycopg://a:b@c:1/d"


def test_celery_urls_default_to_redis_url() -> None:
    settings = make_settings(redis_url="redis://cache:6379/2")

    assert settings.broker_url == "redis://cache:6379/2"
    assert settings.result_backend_url == "redis://cache:6379/2"


def test_live_trading_is_disabled_by_default() -> None:
    assert make_settings().live_trading_enabled is False


def test_valid_settings_pass_startup_validation() -> None:
    validate_settings(make_settings())


def test_startup_is_refused_when_live_trading_is_enabled() -> None:
    with pytest.raises(StartupValidationError, match="LIVE_TRADING_ENABLED"):
        validate_settings(make_settings(live_trading_enabled=True))


def test_startup_is_refused_without_database_password() -> None:
    with pytest.raises(StartupValidationError, match="POSTGRES_PASSWORD"):
        validate_settings(make_settings(postgres_password=SecretStr("")))


def test_production_requires_admin_api_key() -> None:
    with pytest.raises(StartupValidationError, match="ADMIN_API_KEY"):
        validate_settings(make_settings(environment="production", admin_api_key=None))


def test_production_rejects_wildcard_cors() -> None:
    with pytest.raises(StartupValidationError, match="CORS_ORIGINS"):
        validate_settings(make_settings(environment="production", cors_origins=["*"]))
