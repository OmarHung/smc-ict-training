"""回測的 Celery task：直接呼叫 task 函式，不需要 broker。"""

import logging
from typing import Any

import pytest
from celery.exceptions import SoftTimeLimitExceeded
from celery.signals import worker_ready
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.jobs import JobStatus
from app.models import BacktestJob, TradingSymbol
from app.repositories.market_data import find_symbol
from app.services import backtest_run
from app.services.backtest_jobs import BASELINE_VARIANT, INTERRUPTED_MESSAGE, RUN_BACKTEST_TASK
from app.services.backtest_run import STOPPED_BY_WORKER_MESSAGE
from app.services.bootstrap import ensure_reference_data
from app.services.job_runner import reopen
from app.workers import backtest_tasks
from app.workers.celery_app import celery_app
from tests.fixtures.backtest_db import give_contract, new_backtest, results_of, store_funding
from tests.fixtures.dataset_db import BTC, store_series
from tests.fixtures.job_locks import held_by_a_worker

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def task_uses_the_test_transaction(db_session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(backtest_tasks, "get_session_factory", lambda: lambda: db_session)


@pytest.fixture
def empty_symbol(db_session: Session, settings: Settings) -> TradingSymbol:
    """只有名稱的 BTC：沒有合約規格，也沒有任何市場資料。"""
    ensure_reference_data(db_session, settings)
    symbol = find_symbol(db_session, settings.default_exchange, BTC)
    assert symbol is not None
    return symbol


@pytest.fixture
def bitcoin(db_session: Session, empty_symbol: TradingSymbol) -> TradingSymbol:
    give_contract(db_session, empty_symbol)
    store_series(db_session, empty_symbol.id)
    store_funding(db_session, empty_symbol.id)
    return empty_symbol


def job_of(session: Session, job: BacktestJob) -> BacktestJob:
    return session.get_one(BacktestJob, job.id)


class TestTask:
    def test_task_is_registered_under_the_name_the_api_dispatches(self) -> None:
        assert RUN_BACKTEST_TASK in celery_app.tasks
        assert celery_app.tasks[RUN_BACKTEST_TASK].name == "backtesting.run"

    def test_time_limits_leave_room_for_the_backtest_to_stop_itself(
        self, settings: Settings
    ) -> None:
        task = celery_app.tasks[RUN_BACKTEST_TASK]

        assert settings.backtest_time_limit_seconds < task.soft_time_limit < task.time_limit

    def test_task_runs_the_backtest_and_reports_each_strategy(
        self, db_session: Session, bitcoin: TradingSymbol
    ) -> None:
        job = new_backtest(db_session)

        result = backtest_tasks.run_backtest_task(str(job.id))

        (stored,) = results_of(db_session, job)
        assert result == {
            "backtest_job_id": str(job.id),
            "status": JobStatus.SUCCEEDED.value,
            "results": [
                {
                    "variant": BASELINE_VARIANT,
                    "trades": stored.trade_count,
                    "checksum": stored.checksum,
                }
            ],
        }
        assert stored.trade_count > 0

    def test_expected_failure_is_returned_not_raised(
        self, db_session: Session, empty_symbol: TradingSymbol
    ) -> None:
        job = new_backtest(db_session)

        result = backtest_tasks.run_backtest_task(str(job.id))

        assert result["status"] == "failed"
        assert "尚未同步合約規格" in result["error"]
        assert job_of(db_session, job).status == JobStatus.FAILED.value

    def test_backtest_that_is_already_running_elsewhere_is_skipped(
        self, db_session: Session, bitcoin: TradingSymbol
    ) -> None:
        job = new_backtest(db_session)

        with held_by_a_worker(job.id):
            result = backtest_tasks.run_backtest_task(str(job.id))

        assert result == {"backtest_job_id": str(job.id), "status": "skipped"}
        assert job_of(db_session, job).status == JobStatus.PENDING.value

    def test_soft_time_limit_becomes_a_clear_failure(
        self, db_session: Session, bitcoin: TradingSymbol, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def interrupted(*_: Any, **__: Any) -> None:
            raise SoftTimeLimitExceeded

        monkeypatch.setattr(backtest_run, "simulate", interrupted)
        job = new_backtest(db_session)

        result = backtest_tasks.run_backtest_task(str(job.id))

        assert result == {
            "backtest_job_id": str(job.id),
            "status": "failed",
            "error": STOPPED_BY_WORKER_MESSAGE,
        }
        found = job_of(db_session, job)
        assert (found.status, found.stage) == (JobStatus.FAILED.value, "simulating")
        assert results_of(db_session, job) == []

    def test_unexpected_error_fails_the_task(
        self, db_session: Session, bitcoin: TradingSymbol, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def broken(*_: Any, **__: Any) -> None:
            raise RuntimeError("boom")

        monkeypatch.setattr(backtest_run, "simulate", broken)
        job = new_backtest(db_session)

        with pytest.raises(RuntimeError):
            backtest_tasks.run_backtest_task(str(job.id))

        assert job_of(db_session, job).status == JobStatus.FAILED.value

    def test_message_for_a_failed_backtest_does_not_run_it_again(
        self, db_session: Session, empty_symbol: TradingSymbol
    ) -> None:
        job = new_backtest(db_session)
        backtest_tasks.run_backtest_task(str(job.id))

        result = backtest_tasks.run_backtest_task(str(job.id))

        assert result == {"backtest_job_id": str(job.id), "status": "failed", "results": []}
        assert job_of(db_session, job).attempts == 1

    def test_message_for_a_finished_backtest_reports_the_stored_results(
        self, db_session: Session, bitcoin: TradingSymbol
    ) -> None:
        job = new_backtest(db_session)
        first = backtest_tasks.run_backtest_task(str(job.id))

        second = backtest_tasks.run_backtest_task(str(job.id))

        assert second == first
        assert job_of(db_session, job).attempts == 1


class TestRecovery:
    def running_job(self, session: Session) -> BacktestJob:
        job = new_backtest(session)
        job.status = JobStatus.RUNNING.value
        session.commit()
        return job

    def test_backtest_interrupted_by_a_worker_restart_is_marked_failed(
        self, db_session: Session, bitcoin: TradingSymbol
    ) -> None:
        job = self.running_job(db_session)

        backtest_tasks.recover_interrupted_backtests()

        found = job_of(db_session, job)
        assert found.status == JobStatus.FAILED.value
        assert found.error_message == INTERRUPTED_MESSAGE

    def test_backtest_that_is_still_running_is_left_alone(
        self, db_session: Session, bitcoin: TradingSymbol
    ) -> None:
        job = self.running_job(db_session)

        with held_by_a_worker(job.id):
            backtest_tasks.recover_interrupted_backtests()

        assert job_of(db_session, job).status == JobStatus.RUNNING.value

    def test_recovery_runs_when_the_worker_starts(self, monkeypatch: pytest.MonkeyPatch) -> None:
        calls: list[str] = []
        monkeypatch.setattr(
            backtest_tasks, "recover_interrupted_backtests", lambda: calls.append("recovered")
        )

        worker_ready.send(sender="test-worker")

        assert calls == ["recovered"]

    def test_recovery_problem_does_not_stop_the_worker(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def no_database() -> None:
            raise RuntimeError("database is down")

        monkeypatch.setattr(backtest_tasks, "get_session_factory", lambda: no_database)

        backtest_tasks.recover_interrupted_backtests()

    def test_recovery_that_fails_half_way_is_logged_and_closes_its_connection(
        self, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        closed: list[bool] = []

        class Connection:
            def close(self) -> None:
                closed.append(True)

        def broken(_: object) -> None:
            raise RuntimeError("lock timeout")

        monkeypatch.setattr(backtest_tasks, "get_session_factory", lambda: Connection)
        monkeypatch.setattr(backtest_tasks, "fail_interrupted_backtests", broken)

        with caplog.at_level(logging.ERROR):
            backtest_tasks.recover_interrupted_backtests()

        assert closed == [True]
        assert "檢查中斷的回測時發生錯誤" in caplog.text

    def test_retry_made_while_the_worker_was_down_is_not_lost(
        self, db_session: Session, bitcoin: TradingSymbol
    ) -> None:
        job = self.running_job(db_session)
        reopen(job)  # 使用者在 worker 停機期間要求重試
        db_session.commit()

        backtest_tasks.recover_interrupted_backtests()
        result = backtest_tasks.run_backtest_task(str(job.id))

        assert result["status"] == JobStatus.SUCCEEDED.value
