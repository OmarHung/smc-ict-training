"""資料集建置的 Celery task：直接呼叫 task 函式，不需要 broker。"""

import uuid

import pytest
from celery.exceptions import SoftTimeLimitExceeded
from celery.signals import worker_ready
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.jobs import JobStatus
from app.database.locks import uuid_lock_key
from app.models import DatasetVersion, TradingSymbol
from app.repositories.market_data import find_symbol
from app.services import dataset_build
from app.services.bootstrap import ensure_reference_data
from app.services.dataset_build import DatasetVersionNotFoundError, create_dataset_version
from app.workers import dataset_tasks
from app.workers.celery_app import celery_app
from tests.fixtures.dataset_db import BTC, make_recipe, store_series

pytestmark = pytest.mark.integration


@pytest.fixture
def symbol(db_session: Session, settings: Settings) -> TradingSymbol:
    ensure_reference_data(db_session, settings)
    found = find_symbol(db_session, settings.default_exchange, BTC)
    assert found is not None
    return found


@pytest.fixture(autouse=True)
def task_uses_the_test_transaction(db_session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(dataset_tasks, "get_session_factory", lambda: lambda: db_session)


def pending_version(session: Session) -> DatasetVersion:
    return create_dataset_version(
        session, name="task-set", description=None, recipe=make_recipe(), requested_by="test"
    )


def test_task_builds_the_dataset_and_reports_what_was_stored(
    db_session: Session, symbol: TradingSymbol
) -> None:
    store_series(db_session, symbol.id)
    version = pending_version(db_session)

    result = dataset_tasks.build_dataset_task(str(version.id))

    assert result == {
        "dataset_version_id": str(version.id),
        "status": JobStatus.SUCCEEDED.value,
        "setup_count": version.setup_count,
        "sample_count": version.sample_count,
        "quality_status": "warn",
        "content_checksum": version.content_checksum,
    }
    assert version.status == JobStatus.SUCCEEDED
    assert version.sample_count > 50


def test_expected_failure_is_reported_without_raising(
    db_session: Session, symbol: TradingSymbol
) -> None:
    version = pending_version(db_session)  # 沒有任何 K 線

    result = dataset_tasks.build_dataset_task(str(version.id))

    assert (result["dataset_version_id"], result["status"]) == (str(version.id), "failed")
    assert "沒有已收盤的 K 線" in result["error"]
    assert version.status == JobStatus.FAILED


def test_task_respects_the_configured_bar_limit(
    db_session: Session, symbol: TradingSymbol, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    store_series(db_session, symbol.id)
    version = pending_version(db_session)
    monkeypatch.setattr(settings, "dataset_max_bars", 100)

    result = dataset_tasks.build_dataset_task(str(version.id))

    assert result["status"] == "failed"
    assert "上限 100 根" in result["error"]


def test_task_passes_the_configured_time_limit(
    db_session: Session, symbol: TradingSymbol, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    store_series(db_session, symbol.id)
    version = pending_version(db_session)
    monkeypatch.setattr(settings, "dataset_time_limit_seconds", 0)

    result = dataset_tasks.build_dataset_task(str(version.id))

    assert result["status"] == "failed"
    assert "時間上限" in result["error"]


def test_task_fails_for_an_unknown_version(db_session: Session) -> None:
    with pytest.raises(DatasetVersionNotFoundError):
        dataset_tasks.build_dataset_task(str(uuid.uuid4()))


def test_redelivered_task_is_skipped_while_the_build_is_still_running(
    db_session: Session, symbol: TradingSymbol
) -> None:
    store_series(db_session, symbol.id)
    version = pending_version(db_session)
    first_worker = db_session.get_bind().engine.connect()
    try:
        first_worker.execute(
            text("SELECT pg_advisory_lock(:key)"), {"key": uuid_lock_key(version.id)}
        )

        result = dataset_tasks.build_dataset_task(str(version.id))
    finally:
        first_worker.close()

    assert result == {"dataset_version_id": str(version.id), "status": "skipped"}
    assert version.status == JobStatus.PENDING


def test_worker_loads_the_dataset_task() -> None:
    celery_app.loader.import_default_modules()

    assert dataset_tasks.BUILD_DATASET_TASK in celery_app.tasks
    assert "app.workers.dataset_tasks" in celery_app.conf.include


def test_task_has_a_hard_time_limit_above_the_configured_one(settings: Settings) -> None:
    task = celery_app.tasks[dataset_tasks.BUILD_DATASET_TASK]

    assert task.time_limit is not None
    assert task.time_limit > settings.dataset_time_limit_seconds


def test_task_has_a_soft_time_limit_between_the_configured_and_the_hard_one(
    settings: Settings,
) -> None:
    task = celery_app.tasks[dataset_tasks.BUILD_DATASET_TASK]

    assert task.soft_time_limit is not None
    assert settings.dataset_time_limit_seconds < task.soft_time_limit < task.time_limit


def test_build_stopped_by_the_soft_time_limit_is_reported_as_a_failed_build(
    db_session: Session, symbol: TradingSymbol, monkeypatch: pytest.MonkeyPatch
) -> None:
    def stopped_by_the_worker(*_: object) -> None:
        raise SoftTimeLimitExceeded

    store_series(db_session, symbol.id)
    version = pending_version(db_session)
    monkeypatch.setattr(dataset_build, "dataset_statistics", stopped_by_the_worker)

    result = dataset_tasks.build_dataset_task(str(version.id))

    assert result["status"] == "failed"
    assert "時間上限" in result["error"]
    assert version.status == JobStatus.FAILED
    assert "時間上限" in (version.error_message or "")


def test_worker_startup_marks_interrupted_builds_as_failed(db_session: Session) -> None:
    """worker 被強制結束時，建置到一半的版本會停在 running；下次啟動時要如實標成失敗。"""
    version = pending_version(db_session)
    version.status = JobStatus.RUNNING.value
    db_session.flush()

    dataset_tasks.recover_interrupted_builds()

    assert version.status == JobStatus.FAILED
    assert "中斷" in (version.error_message or "")


def test_retry_made_while_the_worker_was_down_is_not_lost(
    db_session: Session, symbol: TradingSymbol
) -> None:
    """worker 中斷後、重啟前按了 retry：版本已經改回 pending。

    重啟時的檢查只處理 running，不會把它標成失敗；排隊中的那則訊息接著把它建完。
    """
    store_series(db_session, symbol.id)
    version = pending_version(db_session)
    version.attempts = 1  # 上一次建置到一半就中斷
    db_session.commit()

    dataset_tasks.recover_interrupted_builds()
    result = dataset_tasks.build_dataset_task(str(version.id))

    # 檢查與建置各自關閉過 session，原本的物件已經脫離，要重新讀取
    stored = db_session.get(DatasetVersion, version.id)
    assert stored is not None
    assert result["status"] == "succeeded"
    assert (stored.status, stored.attempts, stored.error_message) == ("succeeded", 2, None)


def test_worker_startup_recovery_never_stops_the_worker(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken_factory() -> None:
        raise RuntimeError("資料庫連不上")

    monkeypatch.setattr(dataset_tasks, "get_session_factory", lambda: broken_factory)

    dataset_tasks.recover_interrupted_builds()  # 不拋出例外


def test_worker_startup_recovery_survives_a_failing_check(
    db_session: Session, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def failing_check(session: Session) -> list[uuid.UUID]:
        raise RuntimeError("查詢失敗")

    monkeypatch.setattr(dataset_tasks, "fail_interrupted_builds", failing_check)

    dataset_tasks.recover_interrupted_builds()  # 不拋出例外

    assert "檢查中斷的資料集建置時發生錯誤" in caplog.text


def test_interrupted_builds_are_checked_when_the_worker_is_ready(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    monkeypatch.setattr(
        dataset_tasks, "recover_interrupted_builds", lambda: calls.append("checked")
    )

    worker_ready.send(sender="test-worker")

    assert calls == ["checked"]
