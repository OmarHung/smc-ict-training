"""LLM 審查的 Celery task：直接呼叫 task 函式，不需要 broker。"""

from typing import Any

import pytest
from celery.exceptions import SoftTimeLimitExceeded
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.jobs import JobStatus
from app.models import ReviewSet
from app.modules.llm.types import TokenPrices
from app.services import review_run
from app.services.review_jobs import INTERRUPTED_MESSAGE, RUN_REVIEW_TASK
from app.services.review_run import STOPPED_MESSAGE
from app.workers import review_tasks
from app.workers.celery_app import celery_app
from tests.fixtures.job_locks import held_by_a_worker
from tests.fixtures.review_db import new_review, store_bitcoin

pytestmark = pytest.mark.integration
OFFLINE = {"llm_provider": "offline"}


@pytest.fixture(autouse=True)
def task_uses_the_test_transaction(db_session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(review_tasks, "get_session_factory", lambda: lambda: db_session)


def use_settings(monkeypatch: pytest.MonkeyPatch, settings: Settings, **changes: Any) -> None:
    changed = settings.model_copy(update=changes)
    monkeypatch.setattr(review_tasks, "get_settings", lambda: changed)


def stored(session: Session, record: ReviewSet) -> ReviewSet:
    return session.get_one(ReviewSet, record.id)


def test_task_is_registered_with_limits_after_the_reviews_own(settings: Settings) -> None:
    task = celery_app.tasks[RUN_REVIEW_TASK]
    assert settings.review_time_limit_seconds < task.soft_time_limit < task.time_limit


def test_task_runs_the_review(
    db_session: Session, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    store_bitcoin(db_session, settings)
    use_settings(monkeypatch, settings, **OFFLINE)
    record = new_review(db_session)

    result = review_tasks.run_review_task(str(record.id))

    assert result["status"] == JobStatus.SUCCEEDED.value
    assert result["outcomes"] == stored(db_session, record).outcome_counts


def test_missing_configuration_fails_the_job_instead_of_leaving_it_pending(
    db_session: Session, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_settings(monkeypatch, settings)
    record = new_review(db_session)

    result = review_tasks.run_review_task(str(record.id))

    assert result["status"] == "failed"
    saved = stored(db_session, record)
    assert saved.status == JobStatus.FAILED.value
    assert "沒有啟用 LLM" in (saved.error_message or "")


def test_soft_time_limit_is_reported_as_stopped(
    db_session: Session, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    def interrupted(*_: Any, **__: Any) -> None:
        raise SoftTimeLimitExceeded

    use_settings(monkeypatch, settings, **OFFLINE)
    monkeypatch.setattr(review_run, "load_models", interrupted)
    record = new_review(db_session)

    review_tasks.run_review_task(str(record.id))

    assert stored(db_session, record).error_message == STOPPED_MESSAGE


def test_duplicate_delivery_is_skipped(
    db_session: Session, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_settings(monkeypatch, settings, **OFFLINE)
    record = new_review(db_session)

    with held_by_a_worker(record.id):
        result = review_tasks.run_review_task(str(record.id))

    assert result["status"] == "skipped"


def test_worker_start_marks_interrupted_reviews(db_session: Session) -> None:
    record = new_review(db_session)
    record.status = JobStatus.RUNNING.value
    db_session.commit()

    review_tasks.recover_interrupted_reviews()

    saved = stored(db_session, record)
    assert (saved.status, saved.error_message) == (JobStatus.FAILED.value, INTERRUPTED_MESSAGE)


def test_recovery_survives_a_database_failure(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken() -> None:
        raise OSError("down")

    monkeypatch.setattr(review_tasks, "get_session_factory", broken)
    review_tasks.recover_interrupted_reviews()
    monkeypatch.undo()

    def fails(_: Session) -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(review_tasks, "fail_interrupted_reviews", fails)
    review_tasks.recover_interrupted_reviews()
    assert "無法檢查中斷的審查" in caplog.text
    assert "檢查中斷的審查時發生錯誤" in caplog.text


def test_prices_need_all_four_values(settings: Settings) -> None:
    partial = settings.model_copy(update={"llm_price_input": 4.0})
    full = settings.model_copy(
        update={
            "llm_price_input": 4.0,
            "llm_price_output": 20.0,
            "llm_price_cache_read": 0.2,
            "llm_price_cache_write": 5.0,
        }
    )
    assert review_tasks.token_prices(partial) is None
    assert review_tasks.token_prices(full) == TokenPrices(4.0, 20.0, 0.2, 5.0)
