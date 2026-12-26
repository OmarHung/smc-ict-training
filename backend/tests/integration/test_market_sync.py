"""同步流程整合測試：回補、增量同步、斷線恢復、品質報告。使用假的資料來源，不需要網路。"""

import uuid
from datetime import datetime, timedelta

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.timeframes import Timeframe
from app.models import (
    DataQualityReport,
    DataSyncJob,
    FundingRateRecord,
    MarketCandle,
    OpenInterestRecord,
    OrderBookSnapshotRecord,
    TradingSymbol,
)
from app.modules.market_data.errors import ProviderUnavailableError
from app.modules.market_data.types import FundingRate
from app.repositories.market_data import find_symbol, load_candles, upsert_candles
from app.services import market_sync
from app.services.bootstrap import ensure_reference_data
from app.services.market_sync import (
    JobStatus,
    SyncDataType,
    SyncJobAlreadyRunningError,
    SyncMode,
    create_sync_job,
    job_lock_key,
    run_sync_job,
)
from tests.fixtures.market import T0, FakeProvider, make_candle

pytestmark = pytest.mark.integration

H1 = Timeframe.H1
NOW = T0 + timedelta(hours=48)  # 測試中的「現在」：前 48 根 1H K 線都已收盤


@pytest.fixture
def symbol(db_session: Session, settings: Settings) -> TradingSymbol:
    ensure_reference_data(db_session, settings)
    found = find_symbol(db_session, settings.default_exchange, settings.default_symbols[0])
    assert found is not None
    return found


def candle_job(
    session: Session,
    symbol: TradingSymbol,
    *,
    mode: SyncMode = SyncMode.BACKFILL,
    start: datetime | None = T0,
    end: datetime | None = NOW,
) -> DataSyncJob:
    return create_sync_job(
        session,
        symbol_id=symbol.id,
        data_type=SyncDataType.CANDLES,
        mode=mode,
        timeframe=H1,
        range_start=start,
        range_end=end,
        requested_by="test",
    )


def stored_hours(session: Session, symbol: TradingSymbol, *, closed_only: bool = True) -> list[int]:
    candles = load_candles(
        session, symbol.id, H1, T0, T0 + timedelta(days=30), closed_only=closed_only
    )
    return [int((c.open_time - T0).total_seconds() // 3600) for c in candles]


def latest_report(session: Session) -> DataQualityReport:
    report = session.scalars(
        select(DataQualityReport).order_by(DataQualityReport.id.desc())
    ).first()
    assert report is not None
    return report


def test_backfill_stores_every_candle_in_the_requested_range(
    db_session: Session, symbol: TradingSymbol
) -> None:
    provider = FakeProvider([make_candle(i) for i in range(48)], page_size=10)
    job = candle_job(db_session, symbol)

    result = run_sync_job(db_session, provider, job.id, now=NOW)

    assert result.status == JobStatus.SUCCEEDED
    assert stored_hours(db_session, symbol) == list(range(48))
    assert (result.rows_fetched, result.rows_inserted) == (48, 48)
    assert result.finished_at is not None


def test_backfill_writes_a_passing_quality_report_for_complete_data(
    db_session: Session, symbol: TradingSymbol
) -> None:
    provider = FakeProvider([make_candle(i) for i in range(48)])
    job = candle_job(db_session, symbol)

    run_sync_job(db_session, provider, job.id, now=NOW)

    report = latest_report(db_session)
    assert report.status == "pass"
    assert (report.total_rows, report.expected_rows, report.missing_count) == (48, 48, 0)
    assert report.sync_job_id == job.id


def test_missing_candles_are_reported_as_gaps(db_session: Session, symbol: TradingSymbol) -> None:
    present = [make_candle(i) for i in range(48) if i not in (10, 11, 30)]
    job = candle_job(db_session, symbol)

    run_sync_job(db_session, FakeProvider(present), job.id, now=NOW)

    report = latest_report(db_session)
    assert report.status == "warn"
    assert report.missing_count == 3
    assert [gap["missing"] for gap in report.gaps] == [2, 1]


def test_running_the_same_backfill_twice_does_not_duplicate_data(
    db_session: Session, symbol: TradingSymbol
) -> None:
    provider = FakeProvider([make_candle(i) for i in range(24)])
    run_sync_job(db_session, provider, candle_job(db_session, symbol).id, now=NOW)

    second = run_sync_job(db_session, provider, candle_job(db_session, symbol).id, now=NOW)

    assert db_session.scalar(select(func.count()).select_from(MarketCandle)) == 24
    assert (second.rows_inserted, second.rows_updated) == (0, 0)


def test_invalid_candles_are_rejected_and_fail_the_quality_report(
    db_session: Session, symbol: TradingSymbol
) -> None:
    candles = [make_candle(i) for i in range(5)]
    candles[2] = make_candle(2, high=1.0)  # high 低於 open / close
    job = candle_job(db_session, symbol, end=T0 + timedelta(hours=5))

    result = run_sync_job(db_session, FakeProvider(candles), job.id, now=NOW)

    report = latest_report(db_session)
    assert stored_hours(db_session, symbol) == [0, 1, 3, 4]
    assert result.rows_rejected == 1
    assert report.status == "fail"
    assert report.invalid_count == 1
    assert report.issues[0]["code"] == "high_below_body"


def test_candle_still_forming_is_stored_as_unclosed(
    db_session: Session, symbol: TradingSymbol
) -> None:
    candles = [make_candle(i) for i in range(48)] + [make_candle(48, is_closed=False)]
    job = candle_job(db_session, symbol, end=None)

    run_sync_job(db_session, FakeProvider(candles), job.id, now=NOW + timedelta(minutes=30))

    assert stored_hours(db_session, symbol) == list(range(48))
    assert stored_hours(db_session, symbol, closed_only=False)[-1] == 48


def test_candle_claimed_closed_before_its_close_time_is_stored_as_unclosed(
    db_session: Session, symbol: TradingSymbol
) -> None:
    """防禦性檢查：即使資料來源誤標為已收盤，收盤時間還沒到就不能當成已確認。"""
    candles = [make_candle(i) for i in range(49)]  # 第 48 根在 NOW+30m 時其實還沒收盤
    job = candle_job(db_session, symbol, end=None)

    run_sync_job(db_session, FakeProvider(candles), job.id, now=NOW + timedelta(minutes=30))

    assert stored_hours(db_session, symbol)[-1] == 47


def test_interrupted_backfill_keeps_progress_and_resumes_from_the_cursor(
    db_session: Session, symbol: TradingSymbol
) -> None:
    provider = FakeProvider([make_candle(i) for i in range(48)], page_size=10, fail_on_calls={3})
    job = candle_job(db_session, symbol)

    with pytest.raises(ProviderUnavailableError):
        run_sync_job(db_session, provider, job.id, now=NOW)

    assert job.status == JobStatus.FAILED
    assert job.progress_cursor == T0 + timedelta(hours=28)
    assert stored_hours(db_session, symbol) == list(range(28, 48))  # 已完成的頁面有保留
    assert "模擬連線中斷" in (job.error_message or "")

    requests_before_resume = len(provider.candle_requests)
    resumed = run_sync_job(db_session, provider, job.id, now=NOW)

    assert resumed.status == JobStatus.SUCCEEDED
    assert stored_hours(db_session, symbol) == list(range(48))
    assert resumed.attempts == 2
    assert resumed.error_message is None
    # 恢復後從游標（28h）繼續，不重新抓取已完成的部分
    assert provider.candle_requests[requests_before_resume] == T0 + timedelta(hours=28)


def test_incremental_sync_continues_from_the_latest_stored_candle(
    db_session: Session, symbol: TradingSymbol
) -> None:
    upsert_candles(db_session, symbol.id, H1, [make_candle(i) for i in range(20)], source="test")
    provider = FakeProvider([make_candle(i) for i in range(48)], page_size=100)
    job = candle_job(db_session, symbol, mode=SyncMode.INCREMENTAL, start=None, end=None)

    result = run_sync_job(db_session, provider, job.id, now=NOW)

    assert stored_hours(db_session, symbol) == list(range(48))
    assert result.rows_inserted == 28
    assert result.range_start == T0 + timedelta(hours=19)


def test_incremental_sync_finalises_a_previously_unclosed_candle(
    db_session: Session, symbol: TradingSymbol
) -> None:
    forming = make_candle(5, close=1.0, low=1.0, is_closed=False)
    upsert_candles(
        db_session, symbol.id, H1, [*[make_candle(i) for i in range(5)], forming], source="test"
    )
    provider = FakeProvider([make_candle(i) for i in range(8)])
    job = candle_job(db_session, symbol, mode=SyncMode.INCREMENTAL, start=None, end=None)

    result = run_sync_job(db_session, provider, job.id, now=NOW)

    stored = load_candles(db_session, symbol.id, H1, T0, T0 + timedelta(hours=8))
    assert stored == [make_candle(i) for i in range(8)]
    assert result.rows_updated == 1


def test_instrument_sync_stores_the_contract_specification_from_the_exchange(
    db_session: Session, symbol: TradingSymbol
) -> None:
    job = create_sync_job(
        db_session,
        symbol_id=symbol.id,
        data_type=SyncDataType.INSTRUMENT,
        mode=SyncMode.SNAPSHOT,
        requested_by="test",
    )

    run_sync_job(db_session, FakeProvider(), job.id, now=NOW)

    assert (symbol.contract_value, symbol.tick_size, symbol.min_order_size) == (0.01, 0.1, 0.01)
    assert (symbol.base_asset, symbol.quote_asset) == ("BTC", "USDT")
    assert symbol.spec_synced_at == NOW


def test_funding_rate_backfill_stores_rates_without_duplicates(
    db_session: Session, symbol: TradingSymbol
) -> None:
    def funding_job() -> DataSyncJob:
        return create_sync_job(
            db_session,
            symbol_id=symbol.id,
            data_type=SyncDataType.FUNDING_RATE,
            mode=SyncMode.BACKFILL,
            range_start=T0,
            range_end=NOW,
            requested_by="test",
        )

    provider = FakeProvider()
    run_sync_job(db_session, provider, funding_job().id, now=NOW)
    run_sync_job(db_session, provider, funding_job().id, now=NOW)

    times = list(
        db_session.scalars(
            select(FundingRateRecord.funding_time).order_by(FundingRateRecord.funding_time)
        )
    )
    assert times == [T0 + timedelta(hours=8 * i) for i in range(6)]


def test_funding_rates_that_cannot_be_used_are_rejected_and_counted(
    db_session: Session, symbol: TradingSymbol
) -> None:
    # 交易所回傳不是有限的數值或大到不合理的費率時：不可以存下來（存了就不會被覆寫）
    provider = FakeProvider()
    broken = {1: float("nan"), 3: float("inf"), 4: 5.0}
    provider.funding = [
        FundingRate(rate.funding_time, broken.get(index, rate.funding_rate), rate.realized_rate)
        for index, rate in enumerate(provider.funding)
    ]
    job = create_sync_job(
        db_session,
        symbol_id=symbol.id,
        data_type=SyncDataType.FUNDING_RATE,
        mode=SyncMode.BACKFILL,
        range_start=T0,
        range_end=NOW,
        requested_by="test",
    )

    run_sync_job(db_session, provider, job.id, now=NOW)

    times = list(
        db_session.scalars(
            select(FundingRateRecord.funding_time).order_by(FundingRateRecord.funding_time)
        )
    )
    assert times == [T0 + timedelta(hours=8 * i) for i in (0, 2, 5)]
    db_session.refresh(job)
    assert (job.status, job.rows_inserted, job.rows_rejected) == ("succeeded", 3, 3)


def test_snapshot_jobs_store_open_interest_and_order_book(
    db_session: Session, symbol: TradingSymbol
) -> None:
    for data_type in (SyncDataType.OPEN_INTEREST, SyncDataType.ORDER_BOOK):
        job = create_sync_job(
            db_session,
            symbol_id=symbol.id,
            data_type=data_type,
            mode=SyncMode.SNAPSHOT,
            requested_by="test",
        )
        run_sync_job(db_session, FakeProvider(), job.id, now=NOW)

    open_interest = db_session.scalars(select(OpenInterestRecord)).one()
    book = db_session.scalars(select(OrderBookSnapshotRecord)).one()
    assert open_interest.open_interest == 1000.0
    assert (book.best_bid, book.best_ask) == (99.9, 100.1)
    assert book.spread == pytest.approx(0.2)


def test_finish_time_is_recorded_when_the_job_actually_ends(
    db_session: Session, symbol: TradingSymbol, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange：時鐘每被讀取一次就前進 5 分鐘，模擬長時間執行的回補
    ticks = iter(NOW + timedelta(minutes=5 * step) for step in range(100))
    monkeypatch.setattr(market_sync, "_utc_now", lambda: next(ticks))
    provider = FakeProvider([make_candle(i) for i in range(48)], page_size=10)
    job = candle_job(db_session, symbol)

    # Act
    result = run_sync_job(db_session, provider, job.id)

    # Assert
    assert result.started_at == NOW
    assert result.finished_at is not None
    assert result.finished_at > result.started_at


def test_failure_time_is_recorded_when_the_job_actually_fails(
    db_session: Session, symbol: TradingSymbol, monkeypatch: pytest.MonkeyPatch
) -> None:
    ticks = iter(NOW + timedelta(minutes=5 * step) for step in range(100))
    monkeypatch.setattr(market_sync, "_utc_now", lambda: next(ticks))
    provider = FakeProvider([make_candle(i) for i in range(48)], page_size=10, fail_on_calls={2})
    job = candle_job(db_session, symbol)

    with pytest.raises(ProviderUnavailableError):
        run_sync_job(db_session, provider, job.id)

    db_session.refresh(job)
    assert job.status == JobStatus.FAILED
    assert job.finished_at is not None and job.started_at is not None
    assert job.finished_at > job.started_at


def test_backfill_without_a_start_time_is_rejected(
    db_session: Session, symbol: TradingSymbol
) -> None:
    with pytest.raises(ValueError, match="range_start"):
        candle_job(db_session, symbol, start=None)


def test_incremental_sync_reconfirms_an_unclosed_candle_older_than_the_latest_closed_one(
    db_session: Session, symbol: TradingSymbol
) -> None:
    # Arrange：第 20 根在某次回補時還在形成中，之後的資料是另一次回補補上的
    stored = [make_candle(i) for i in range(48)]
    stored[20] = make_candle(20, close=1.0, low=1.0, is_closed=False)
    upsert_candles(db_session, symbol.id, H1, stored, source="test")
    provider = FakeProvider([make_candle(i) for i in range(48)], page_size=100)
    job = candle_job(db_session, symbol, mode=SyncMode.INCREMENTAL, start=None, end=None)

    # Act
    result = run_sync_job(db_session, provider, job.id, now=NOW)

    # Assert
    assert stored_hours(db_session, symbol) == list(range(48))
    assert load_candles(db_session, symbol.id, H1, T0, NOW)[20] == make_candle(20)
    assert result.range_start == T0 + timedelta(hours=20)
    assert result.rows_updated == 1


def test_unclosed_candle_whose_close_time_has_passed_downgrades_the_report(
    db_session: Session, symbol: TradingSymbol
) -> None:
    # 資料來源一直回報第 3 根尚未收盤，但它的收盤時間早就過了
    candles = [make_candle(i) for i in range(6)]
    candles[3] = make_candle(3, is_closed=False)
    job = candle_job(db_session, symbol, end=T0 + timedelta(hours=6))

    run_sync_job(db_session, FakeProvider(candles), job.id, now=NOW)

    report = latest_report(db_session)
    assert report.status == "warn"
    assert (report.missing_count, report.unclosed_count) == (0, 1)
    assert report.issues == [
        {
            "open_time": (T0 + timedelta(hours=3)).isoformat(),
            "code": "stale_unclosed",
            "message": "收盤時間已過，但尚未確認為已收盤",
        }
    ]


def test_candles_rejected_before_an_interruption_still_fail_the_final_report(
    db_session: Session, symbol: TradingSymbol
) -> None:
    candles = [make_candle(i) for i in range(48)]
    candles[45] = make_candle(45, high=1.0)  # 在第一頁（最新的那頁）
    provider = FakeProvider(candles, page_size=10, fail_on_calls={3})
    job = candle_job(db_session, symbol)
    with pytest.raises(ProviderUnavailableError):
        run_sync_job(db_session, provider, job.id, now=NOW)

    resumed = run_sync_job(db_session, provider, job.id, now=NOW)

    report = latest_report(db_session)
    assert resumed.rows_rejected == 1
    assert (report.status, report.invalid_count) == ("fail", 1)


def test_values_too_large_to_store_are_rejected_instead_of_failing_the_job(
    db_session: Session, symbol: TradingSymbol
) -> None:
    candles = [make_candle(i) for i in range(3)]
    candles[1] = make_candle(1, open=1e20, high=1e20, low=1e20, close=1e20)
    job = candle_job(db_session, symbol, end=T0 + timedelta(hours=3))

    result = run_sync_job(db_session, FakeProvider(candles), job.id, now=NOW)

    assert result.status == JobStatus.SUCCEEDED
    assert stored_hours(db_session, symbol) == [0, 2]
    assert latest_report(db_session).issues[0]["code"] == "out_of_range"


class ExplodingProvider(FakeProvider):
    def fetch_candles(self, *args: object, **kwargs: object) -> list:  # type: ignore[override]
        raise RuntimeError("INSERT INTO market_candles ... password=hunter2 host=10.0.0.5")


def test_unexpected_error_details_are_not_stored_where_the_api_can_read_them(
    db_session: Session, symbol: TradingSymbol
) -> None:
    job = candle_job(db_session, symbol)

    with pytest.raises(RuntimeError):
        run_sync_job(db_session, ExplodingProvider(), job.id, now=NOW)

    db_session.refresh(job)
    assert job.status == JobStatus.FAILED
    assert job.error_message is not None
    assert "RuntimeError" in job.error_message
    assert "hunter2" not in job.error_message
    assert "INSERT" not in job.error_message


def test_job_already_being_executed_is_not_run_a_second_time(
    db_session: Session, symbol: TradingSymbol
) -> None:
    # Arrange：另一條連線（另一個 worker）正持有這個工作的鎖
    job = candle_job(db_session, symbol)
    provider = FakeProvider([make_candle(i) for i in range(48)])
    other_worker = db_session.get_bind().engine.connect()
    try:
        other_worker.execute(text("SELECT pg_advisory_lock(:key)"), {"key": job_lock_key(job.id)})

        # Act / Assert
        with pytest.raises(SyncJobAlreadyRunningError):
            run_sync_job(db_session, provider, job.id, now=NOW)
    finally:
        other_worker.close()

    assert (job.status, job.attempts) == (JobStatus.PENDING, 0)
    assert provider.candle_requests == []


def test_job_lock_is_released_after_the_run_so_the_job_can_be_retried(
    db_session: Session, symbol: TradingSymbol
) -> None:
    provider = FakeProvider([make_candle(i) for i in range(48)], page_size=10, fail_on_calls={2})
    job = candle_job(db_session, symbol)
    with pytest.raises(ProviderUnavailableError):
        run_sync_job(db_session, provider, job.id, now=NOW)

    retried = run_sync_job(db_session, provider, job.id, now=NOW)

    assert retried.status == JobStatus.SUCCEEDED


def test_lock_keys_fit_in_a_signed_64_bit_integer() -> None:
    for _ in range(200):
        assert -(2**63) <= job_lock_key(uuid.uuid4()) < 2**63
