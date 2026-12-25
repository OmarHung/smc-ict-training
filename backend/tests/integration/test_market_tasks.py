"""同步工作的 Celery task：直接呼叫 task 函式，不需要 broker。"""

import uuid
from datetime import timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.timeframes import Timeframe
from app.models import DataSyncJob, TradingSymbol
from app.repositories.market_data import find_symbol
from app.services.bootstrap import ensure_reference_data
from app.services.market_sync import (
    JobStatus,
    SyncDataType,
    SyncJobNotFoundError,
    SyncMode,
    create_sync_job,
    job_lock_key,
)
from app.workers import market_tasks
from app.workers.tasks import ping
from tests.fixtures.market import T0, FakeProvider, make_candle

pytestmark = pytest.mark.integration


@pytest.fixture
def symbol(db_session: Session, settings: Settings) -> TradingSymbol:
    ensure_reference_data(db_session, settings)
    found = find_symbol(db_session, settings.default_exchange, settings.default_symbols[0])
    assert found is not None
    return found


@pytest.fixture
def provider(db_session: Session, monkeypatch: pytest.MonkeyPatch) -> FakeProvider:
    """讓 task 使用測試交易與假的資料來源。"""
    fake = FakeProvider([make_candle(i) for i in range(6)])
    monkeypatch.setattr(market_tasks, "get_session_factory", lambda: lambda: db_session)
    monkeypatch.setattr(market_tasks, "get_provider", lambda code: fake)
    return fake


def backfill_job(session: Session, symbol: TradingSymbol) -> DataSyncJob:
    return create_sync_job(
        session,
        symbol_id=symbol.id,
        data_type=SyncDataType.CANDLES,
        mode=SyncMode.BACKFILL,
        timeframe=Timeframe.H1,
        range_start=T0,
        range_end=T0 + timedelta(hours=6),
        requested_by="test",
    )


def test_task_runs_the_job_and_reports_the_row_counts(
    db_session: Session, symbol: TradingSymbol, provider: FakeProvider
) -> None:
    job = backfill_job(db_session, symbol)

    result = market_tasks.run_sync_job_task(str(job.id))

    assert result == {
        "job_id": str(job.id),
        "status": JobStatus.SUCCEEDED.value,
        "rows_fetched": 6,
        "rows_inserted": 6,
        "rows_updated": 0,
        "rows_rejected": 0,
    }


def test_task_fails_for_an_unknown_job(db_session: Session, provider: FakeProvider) -> None:
    with pytest.raises(SyncJobNotFoundError):
        market_tasks.run_sync_job_task(str(uuid.uuid4()))


def test_redelivered_task_is_skipped_while_the_job_is_still_running(
    db_session: Session, symbol: TradingSymbol, provider: FakeProvider
) -> None:
    job = backfill_job(db_session, symbol)
    first_worker = db_session.get_bind().engine.connect()
    try:
        first_worker.execute(text("SELECT pg_advisory_lock(:key)"), {"key": job_lock_key(job.id)})

        result = market_tasks.run_sync_job_task(str(job.id))
    finally:
        first_worker.close()

    assert result == {"job_id": str(job.id), "status": "skipped"}
    assert provider.candle_requests == []


def test_ping_task_reports_ok() -> None:
    assert ping()["status"] == "ok"
