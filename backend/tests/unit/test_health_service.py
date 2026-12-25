from typing import Any

import pytest

from app.core.config import Settings
from app.schemas.system import ComponentHealth
from app.services import health as health_service
from app.services.health import (
    build_health_report,
    check_migrations,
    get_migration_head,
    summarize,
)

pytestmark = pytest.mark.unit

OK = ComponentHealth(status="ok", detail="ok")
DOWN = ComponentHealth(status="down", detail="down")


class BrokenSession:
    """模擬資料庫無法連線的 Session。"""

    async def execute(self, *_: Any, **__: Any) -> Any:
        raise ConnectionError("connection refused")


class ScalarResult:
    def __init__(self, value: Any) -> None:
        self._value = value

    def scalar_one(self) -> Any:
        return self._value

    def scalar(self) -> Any:
        return self._value


class ScriptedSession:
    """依序回傳預先設定好的查詢結果。"""

    def __init__(self, *values: Any) -> None:
        self._values = list(values)

    async def execute(self, *_: Any, **__: Any) -> ScalarResult:
        return ScalarResult(self._values.pop(0))


async def test_migration_check_is_down_when_version_table_is_missing() -> None:
    health = await check_migrations(ScriptedSession(None))  # type: ignore[arg-type]

    assert health.status == "down"
    assert "尚未執行 migration" in health.detail


async def test_migration_check_is_down_when_database_is_behind_code() -> None:
    health = await check_migrations(ScriptedSession("alembic_version", "0000"))  # type: ignore[arg-type]

    assert health.status == "down"
    assert "0000" in health.detail


async def test_migration_check_is_ok_when_database_is_at_head() -> None:
    session = ScriptedSession("alembic_version", get_migration_head())

    health = await check_migrations(session)  # type: ignore[arg-type]

    assert health.status == "ok"


def test_all_components_ok_is_reported_as_ok() -> None:
    assert summarize({"database": OK, "redis": OK, "worker": OK}) == "ok"


def test_database_failure_is_reported_as_down() -> None:
    assert summarize({"database": DOWN, "redis": OK}) == "down"


def test_non_critical_failure_is_reported_as_degraded() -> None:
    assert summarize({"database": OK, "redis": OK, "worker": DOWN}) == "degraded"


async def test_report_is_down_and_skips_dependent_checks_when_database_is_unreachable(
    monkeypatch: pytest.MonkeyPatch, settings: Settings
) -> None:
    async def redis_ok(_: str) -> ComponentHealth:
        return OK

    async def worker_ok() -> ComponentHealth:
        return OK

    monkeypatch.setattr(health_service, "check_redis", redis_ok)
    monkeypatch.setattr(health_service, "check_worker", worker_ok)

    report = await build_health_report(BrokenSession(), settings)  # type: ignore[arg-type]

    assert report.status == "down"
    assert report.components["database"].status == "down"
    assert report.components["migrations"].status == "down"
    assert report.components["redis"].status == "ok"
    # 錯誤細節不應外洩內部例外訊息
    assert "connection refused" not in report.components["database"].detail


async def test_worker_check_is_skipped_when_broker_is_unreachable(
    monkeypatch: pytest.MonkeyPatch, settings: Settings
) -> None:
    async def redis_fails(_: str) -> ComponentHealth:
        raise ConnectionError("redis down")

    async def worker_must_not_run() -> ComponentHealth:
        raise AssertionError("broker 無法連線時不應該檢查 worker")

    monkeypatch.setattr(health_service, "check_redis", redis_fails)
    monkeypatch.setattr(health_service, "check_worker", worker_must_not_run)

    report = await build_health_report(BrokenSession(), settings)  # type: ignore[arg-type]

    assert report.components["redis"].status == "down"
    assert report.components["worker"].status == "down"
