"""Celery 應用程式的建立：worker 與排程（beat）都從這裡啟動。"""

import pytest
from pydantic import SecretStr

from app.core.config import Settings
from app.core.startup import StartupValidationError
from app.services.monitoring_run import MONITOR_TASK
from app.services.pattern_health import PATTERN_HEALTH_TASK
from app.workers import celery_app as celery_module

pytestmark = pytest.mark.unit


def make_settings(**overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "environment": "test",
        "postgres_password": SecretStr("pw"),
        "admin_api_key": SecretStr("key"),
    }
    return Settings(_env_file=None, **{**defaults, **overrides})  # type: ignore[arg-type]


def test_worker_and_scheduler_refuse_to_start_when_live_trading_is_enabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # API 行程在啟動時會拒絕；worker 與排程也不可以在這個設定下執行任何工作
    monkeypatch.setattr(
        celery_module, "get_settings", lambda: make_settings(live_trading_enabled=True)
    )

    with pytest.raises(StartupValidationError, match="LIVE_TRADING_ENABLED"):
        celery_module.create_celery_app()


def test_scheduler_starts_without_database_or_admin_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 排程只把訊息送進佇列：它的容器不需要、也沒有資料庫密碼與管理金鑰
    bare = make_settings(postgres_password=SecretStr(""), admin_api_key=None)
    monkeypatch.setattr(celery_module, "get_settings", lambda: bare)

    app = celery_module.create_celery_app()

    schedule = app.conf.beat_schedule["paper-trading-tick"]
    assert schedule["task"] == celery_module.PAPER_TICK_ALL_TASK
    assert schedule["schedule"] == bare.paper_tick_interval_seconds
    assert schedule["options"] == {"expires": bare.paper_tick_interval_seconds}


def test_monitoring_is_scheduled_under_the_name_of_the_task(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(celery_module, "get_settings", make_settings)

    entry = celery_module.create_celery_app().conf.beat_schedule["monitoring"]

    assert entry["task"] == celery_module.MONITOR_TASK == MONITOR_TASK
    assert entry["schedule"] == entry["options"]["expires"] == 300


def test_pattern_health_is_scheduled_under_the_name_of_the_task(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(celery_module, "get_settings", make_settings)

    entry = celery_module.create_celery_app().conf.beat_schedule["pattern-health"]

    assert entry["task"] == celery_module.PATTERN_HEALTH_TASK == PATTERN_HEALTH_TASK
    assert entry["schedule"] == entry["options"]["expires"]
