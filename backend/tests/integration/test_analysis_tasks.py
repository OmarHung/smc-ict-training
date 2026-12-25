"""分析的 Celery task：直接呼叫 task 函式，不需要 broker。"""

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.jobs import JobStatus
from app.core.timeframes import Timeframe
from app.database.locks import uuid_lock_key
from app.models import AnalysisRun, TradingSymbol
from app.repositories.market_data import find_symbol
from app.services.analysis_run import AnalysisRunNotFoundError, create_analysis_run
from app.services.bootstrap import ensure_reference_data
from app.workers import analysis_tasks
from app.workers.celery_app import celery_app
from tests.fixtures.analysis import store_bars
from tests.fixtures.bars import ohlc_bars
from tests.unit.test_smc_engine import SCENARIO, SMALL

pytestmark = pytest.mark.integration


@pytest.fixture
def symbol(db_session: Session, settings: Settings) -> TradingSymbol:
    ensure_reference_data(db_session, settings)
    found = find_symbol(db_session, settings.default_exchange, settings.default_symbols[0])
    assert found is not None
    return found


@pytest.fixture(autouse=True)
def task_uses_the_test_transaction(db_session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(analysis_tasks, "get_session_factory", lambda: lambda: db_session)


def pending_run(session: Session, symbol: TradingSymbol) -> AnalysisRun:
    return create_analysis_run(
        session, symbol_id=symbol.id, timeframe=Timeframe.M15, config=SMALL, requested_by="test"
    )


def test_task_runs_the_analysis_and_reports_what_was_stored(
    db_session: Session, symbol: TradingSymbol
) -> None:
    store_bars(db_session, symbol.id, ohlc_bars(SCENARIO))
    run = pending_run(db_session, symbol)

    result = analysis_tasks.run_analysis_task(str(run.id))

    assert result["run_id"] == str(run.id)
    assert result["status"] == JobStatus.SUCCEEDED.value
    assert result["bars_processed"] == len(SCENARIO)
    assert result["result_counts"]["market_structures"] == 3
    assert run.status == JobStatus.SUCCEEDED


def test_expected_failure_is_reported_without_raising(
    db_session: Session, symbol: TradingSymbol
) -> None:
    run = pending_run(db_session, symbol)  # 沒有任何 K 線

    result = analysis_tasks.run_analysis_task(str(run.id))

    assert (result["run_id"], result["status"]) == (str(run.id), "failed")
    assert "沒有已收盤的 K 線" in result["error"]
    assert run.status == JobStatus.FAILED


def test_task_respects_the_configured_bar_limit(
    db_session: Session, symbol: TradingSymbol, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    store_bars(db_session, symbol.id, ohlc_bars(SCENARIO))
    run = pending_run(db_session, symbol)
    monkeypatch.setattr(settings, "analysis_max_bars", len(SCENARIO) - 1)

    result = analysis_tasks.run_analysis_task(str(run.id))

    assert result["status"] == "failed"
    assert "上限" in result["error"]


def test_task_fails_for_an_unknown_run(db_session: Session) -> None:
    with pytest.raises(AnalysisRunNotFoundError):
        analysis_tasks.run_analysis_task(str(uuid.uuid4()))


def test_redelivered_task_is_skipped_while_the_analysis_is_still_running(
    db_session: Session, symbol: TradingSymbol
) -> None:
    store_bars(db_session, symbol.id, ohlc_bars(SCENARIO))
    run = pending_run(db_session, symbol)
    first_worker = db_session.get_bind().engine.connect()
    try:
        first_worker.execute(text("SELECT pg_advisory_lock(:key)"), {"key": uuid_lock_key(run.id)})

        result = analysis_tasks.run_analysis_task(str(run.id))
    finally:
        first_worker.close()

    assert result == {"run_id": str(run.id), "status": "skipped"}
    assert run.status == JobStatus.PENDING


def test_worker_loads_the_analysis_task() -> None:
    celery_app.loader.import_default_modules()

    assert analysis_tasks.RUN_ANALYSIS_TASK in celery_app.tasks
    assert "app.workers.analysis_tasks" in celery_app.conf.include
