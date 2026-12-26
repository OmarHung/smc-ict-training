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


def test_settings_repr_and_dump_never_expose_credentials() -> None:
    # 測試失敗輸出、日誌或除錯訊息常會印出設定物件，裡面不可以出現任何密碼
    settings = make_settings(
        postgres_password=SecretStr("pg-secret"),
        redis_url="redis://:redis-secret@cache:6379/0",
        celery_broker_url="redis://:broker-secret@cache:6379/1",
        celery_result_backend="redis://:backend-secret@cache:6379/2",
    )

    exposed = repr(settings) + str(settings.model_dump()) + settings.model_dump_json()

    for secret in ("pg-secret", "redis-secret", "broker-secret", "backend-secret"):
        assert secret not in exposed


def test_explicit_database_url_is_never_exposed() -> None:
    settings = make_settings(DATABASE_URL="postgresql+psycopg://a:url-secret@c:1/d")

    exposed = repr(settings) + str(settings.model_dump()) + settings.model_dump_json()

    assert "url-secret" not in exposed
    assert settings.database_url == "postgresql+psycopg://a:url-secret@c:1/d"


def test_celery_urls_can_be_overridden_separately() -> None:
    settings = make_settings(
        redis_url="redis://cache:6379/0",
        celery_broker_url="redis://cache:6379/1",
        celery_result_backend="redis://cache:6379/2",
    )

    assert settings.broker_url == "redis://cache:6379/1"
    assert settings.result_backend_url == "redis://cache:6379/2"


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


class TestTrackingServer:
    def test_tracking_is_off_unless_a_server_is_configured(self) -> None:
        assert make_settings().mlflow_uri is None

    @pytest.mark.parametrize("blank", ["", "   "])
    def test_blank_address_means_no_tracking(self, blank: str) -> None:
        assert make_settings(mlflow_tracking_uri=blank).mlflow_uri is None

    def test_configured_address_is_used_without_surrounding_spaces(self) -> None:
        settings = make_settings(mlflow_tracking_uri=" http://mlflow:5000 ")

        assert settings.mlflow_uri == "http://mlflow:5000"

    def test_address_with_credentials_is_never_exposed(self) -> None:
        settings = make_settings(mlflow_tracking_uri="https://user:track-secret@mlflow.internal")

        exposed = repr(settings) + str(settings.model_dump()) + settings.model_dump_json()

        assert "track-secret" not in exposed
        assert settings.mlflow_uri == "https://user:track-secret@mlflow.internal"

    @pytest.mark.parametrize(
        "invalid",
        [
            {"training_time_limit_seconds": 0},
            {"training_max_samples": 0},
            {"mlflow_experiment_name": ""},
        ],
    )
    def test_training_limits_must_be_positive(self, invalid: dict[str, object]) -> None:
        with pytest.raises(ValueError):
            make_settings(**invalid)


class TestPaperTrading:
    def test_paper_trading_has_conservative_defaults(self) -> None:
        settings = make_settings()

        assert settings.paper_max_running_sessions == 3
        assert settings.paper_default_session_days == 30
        assert settings.paper_max_session_days == 90
        assert settings.paper_tick_interval_seconds == 60
        assert settings.paper_max_consecutive_failures == 30

    @pytest.mark.parametrize(
        "invalid",
        [
            {"paper_max_running_sessions": 0},
            {"paper_default_session_days": 0},
            {"paper_max_session_days": 0},
            {"paper_tick_interval_seconds": 5},
            {"paper_feed_max_pages": 0},
            {"paper_tick_time_limit_seconds": 0},
            {"paper_max_consecutive_failures": 0},
        ],
    )
    def test_paper_trading_limits_must_be_positive(self, invalid: dict[str, object]) -> None:
        with pytest.raises(ValueError):
            make_settings(**invalid)

    def test_default_session_length_cannot_exceed_the_maximum(self) -> None:
        with pytest.raises(ValueError, match="PAPER_DEFAULT_SESSION_DAYS"):
            make_settings(paper_default_session_days=10, paper_max_session_days=5)
