"""市場資料同步流程（在 worker 內以同步方式執行）。

每抓完一頁就 commit 並更新進度游標，所以：
- 中斷時已完成的頁面不會遺失；
- 重新執行同一個 job 會從游標繼續，不重抓已完成的部分。
"""

import logging
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from enum import StrEnum

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.timeframes import Timeframe, ensure_utc
from app.models import DataSyncJob, TradingSymbol
from app.modules.market_data.backfill import iter_candle_pages, iter_candle_pages_forward
from app.modules.market_data.errors import MarketDataError, ProviderProtocolError
from app.modules.market_data.provider import MarketDataProvider
from app.modules.market_data.types import Candle
from app.modules.market_data.validation import CandleIssue, confirm_closed, normalize_candles
from app.repositories.market_data import (
    apply_instrument_spec,
    insert_order_book_snapshot,
    latest_candle_open_time,
    oldest_unclosed_open_time,
    upsert_candles,
    upsert_funding_rates,
    upsert_open_interest,
)
from app.services.market_quality import write_candle_quality_report

logger = logging.getLogger(__name__)

# 增量同步但資料庫完全沒有資料時，往回抓取的 K 線數量
INCREMENTAL_DEFAULT_LOOKBACK_CANDLES = 500
FUNDING_PAGE_SIZE = 100
ORDER_BOOK_DEPTH = 50
MAX_ERROR_MESSAGE_LENGTH = 1000
INTERNAL_ERROR_MESSAGE = "內部錯誤，詳細內容請查看 worker 日誌"


class SyncDataType(StrEnum):
    CANDLES = "candles"
    INSTRUMENT = "instrument"
    FUNDING_RATE = "funding_rate"
    OPEN_INTEREST = "open_interest"
    ORDER_BOOK = "order_book"


class SyncMode(StrEnum):
    BACKFILL = "backfill"
    INCREMENTAL = "incremental"
    SNAPSHOT = "snapshot"
    IMPORT = "import"
    """從檔案匯入；只由匯入流程建立，不能透過同步 API 請求。"""


class JobStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class SyncJobNotFoundError(LookupError):
    pass


class SyncJobAlreadyRunningError(RuntimeError):
    """同一個同步工作正由另一個執行者處理中。"""


def job_lock_key(job_id: uuid.UUID) -> int:
    """把工作 ID 對應成 PostgreSQL advisory lock 使用的 64 位元整數。"""
    return int.from_bytes(job_id.bytes[:8], "big", signed=True)


@contextmanager
def _exclusive_run(session: Session, job_id: uuid.UUID) -> Iterator[None]:
    """確保同一個工作同時只有一個執行者。

    長時間的工作可能被訊息佇列重新投遞（原本的 worker 還在執行，佇列卻以為它不見了）。
    鎖放在獨立的連線上：worker 異常終止時連線中斷，鎖自動釋放，工作仍可被重新執行。
    """
    key = {"key": job_lock_key(job_id)}
    connection = session.get_bind().engine.connect()
    try:
        connection.execution_options(isolation_level="AUTOCOMMIT")
        if not connection.scalar(text("SELECT pg_try_advisory_lock(:key)"), key):
            raise SyncJobAlreadyRunningError(f"同步工作 {job_id} 正在執行中")
        try:
            yield
        finally:
            try:
                connection.execute(text("SELECT pg_advisory_unlock(:key)"), key)
            except SQLAlchemyError:
                logger.warning("無法釋放同步工作 %s 的鎖，改為關閉連線", job_id)
                connection.invalidate()  # 連線關閉後，資料庫會自動釋放鎖
    finally:
        connection.close()


def _utc_now() -> datetime:
    return datetime.now(UTC)


def create_sync_job(
    session: Session,
    *,
    symbol_id: int,
    data_type: SyncDataType,
    mode: SyncMode,
    requested_by: str,
    timeframe: Timeframe | None = None,
    range_start: datetime | None = None,
    range_end: datetime | None = None,
) -> DataSyncJob:
    if data_type == SyncDataType.CANDLES and timeframe is None:
        raise ValueError("K 線同步必須指定 timeframe")
    if mode == SyncMode.BACKFILL and range_start is None:
        raise ValueError("回補（backfill）必須指定 range_start")
    if range_start and range_end and ensure_utc(range_end) <= ensure_utc(range_start):
        raise ValueError("range_end 必須晚於 range_start")

    job = DataSyncJob(
        id=uuid.uuid4(),
        symbol_id=symbol_id,
        data_type=data_type.value,
        timeframe=timeframe.value if timeframe else None,
        mode=mode.value,
        range_start=ensure_utc(range_start) if range_start else None,
        range_end=ensure_utc(range_end) if range_end else None,
        status=JobStatus.PENDING.value,
        requested_by=requested_by,
    )
    session.add(job)
    session.flush()
    return job


def run_sync_job(
    session: Session,
    provider: MarketDataProvider,
    job_id: uuid.UUID,
    *,
    now: datetime | None = None,
) -> DataSyncJob:
    """執行同步工作。失敗時會把狀態與錯誤訊息寫回 job，再把例外往上拋。

    同一個工作已經在執行時拋出 `SyncJobAlreadyRunningError`，不做任何事。
    """
    job = session.get(DataSyncJob, job_id)
    if job is None:
        raise SyncJobNotFoundError(f"找不到同步工作 {job_id}")
    symbol = session.get(TradingSymbol, job.symbol_id)
    if symbol is None:
        raise SyncJobNotFoundError(f"同步工作 {job_id} 的標的不存在")
    with _exclusive_run(session, job_id):
        return _run_locked(session, provider, job, symbol, now)


def _run_locked(
    session: Session,
    provider: MarketDataProvider,
    job: DataSyncJob,
    symbol: TradingSymbol,
    now: datetime | None,
) -> DataSyncJob:
    # `moment` 是這次執行的基準時刻：決定區間結尾，以及哪些 K 線算已收盤。
    # 測試可以注入固定的 `now`；結束時間則取實際結束的那一刻。
    moment = ensure_utc(now) if now else _utc_now()

    def finished_at() -> datetime:
        return moment if now else _utc_now()

    job.status = JobStatus.RUNNING.value
    job.attempts += 1
    job.started_at = job.started_at or moment
    job.finished_at = None
    job.error_message = None
    session.commit()

    handler = _HANDLERS[SyncDataType(job.data_type)]
    try:
        handler(session, provider, job, symbol, moment)
    except Exception as exc:
        session.rollback()  # 捨棄未完成的那一頁；已 commit 的頁面與游標會保留
        _mark_failed(session, job, exc, finished_at())
        raise

    job.status = JobStatus.SUCCEEDED.value
    job.finished_at = finished_at()
    session.commit()
    logger.info(
        "同步完成 job=%s type=%s tf=%s fetched=%d inserted=%d updated=%d rejected=%d",
        job.id,
        job.data_type,
        job.timeframe,
        job.rows_fetched,
        job.rows_inserted,
        job.rows_updated,
        job.rows_rejected,
    )
    return job


def _public_error_message(exc: Exception) -> str:
    """寫進工作紀錄的錯誤訊息；這個欄位可以透過 API 讀到。

    只有市場資料模組自己定義的例外才保留訊息。其他例外（資料庫、程式錯誤）
    的文字可能夾帶 SQL、參數或連線資訊，只留類別名稱，細節寫在日誌裡。
    """
    if isinstance(exc, MarketDataError):
        return f"{type(exc).__name__}: {exc}"[:MAX_ERROR_MESSAGE_LENGTH]
    return f"{type(exc).__name__}：{INTERNAL_ERROR_MESSAGE}"


def _mark_failed(session: Session, job: DataSyncJob, exc: Exception, moment: datetime) -> None:
    if isinstance(exc, MarketDataError):
        logger.warning("同步失敗 job=%s：%s", job.id, exc)
    else:
        logger.error("同步失敗 job=%s（非預期的錯誤）", job.id, exc_info=exc)
    job.status = JobStatus.FAILED.value
    job.finished_at = moment
    job.error_message = _public_error_message(exc)
    session.commit()


# ---- K 線 ----
def _resolve_candle_range(
    session: Session, job: DataSyncJob, timeframe: Timeframe, now: datetime
) -> tuple[datetime, datetime]:
    end = min(job.range_end, now) if job.range_end else now  # 不可能抓到未來的 K 線
    if job.mode != SyncMode.INCREMENTAL.value:
        if job.range_start is None:
            raise ValueError("回補工作缺少 range_start")
        return job.range_start, end
    if job.progress_cursor is not None and job.range_start is not None:
        return job.range_start, end  # 恢復執行：沿用第一次決定的起點

    # 從最後一根已收盤的 K 線重新確認起；若更早之前還有沒確認到的 K 線
    # （例如某次回補時還在形成中、之後沒有再被涵蓋到），就從那一根開始。
    latest = latest_candle_open_time(session, job.symbol_id, timeframe, closed_only=True)
    unclosed = oldest_unclosed_open_time(session, job.symbol_id, timeframe)
    known = [moment for moment in (latest, unclosed) if moment is not None]
    if known:
        return min(known), end
    lookback = INCREMENTAL_DEFAULT_LOOKBACK_CANDLES * timeframe.delta
    return timeframe.floor(now) - lookback, end


def _sync_candles(
    session: Session,
    provider: MarketDataProvider,
    job: DataSyncJob,
    symbol: TradingSymbol,
    now: datetime,
) -> None:
    timeframe = Timeframe(job.timeframe)
    start, end = _resolve_candle_range(session, job, timeframe, now)
    job.range_start, job.range_end = start, end

    rejected: list[CandleIssue] = []
    duplicates = 0
    for page, cursor in _candle_pages(provider, symbol.symbol, timeframe, start, end, job):
        confirmed = [confirm_closed(candle, timeframe, now) for candle in page]
        normalized = normalize_candles(confirmed, timeframe)
        counts = upsert_candles(
            session, job.symbol_id, timeframe, normalized.candles, source=provider.code
        )
        rejected.extend(normalized.issues)
        duplicates += normalized.duplicates_removed
        job.rows_fetched += len(page)
        job.rows_inserted += counts.inserted
        job.rows_updated += counts.updated
        job.rows_rejected += len({issue.open_time for issue in normalized.issues})
        job.progress_cursor = cursor
        session.commit()  # 每頁 commit：中斷後可從游標繼續

    write_candle_quality_report(
        session,
        symbol_id=job.symbol_id,
        sync_job_id=job.id,
        timeframe=timeframe,
        start=start,
        end=end,
        now=now,
        rejected=rejected,
        duplicates=duplicates,
        rejected_count=job.rows_rejected,
    )


def _candle_pages(
    provider: MarketDataProvider,
    symbol: str,
    timeframe: Timeframe,
    start: datetime,
    end: datetime,
    job: DataSyncJob,
) -> Iterator[tuple[list[Candle], datetime]]:
    """依模式選擇翻頁方向，並統一成 `(K 線, 進度游標)`。

    - 回補：由新到舊。游標是「已完成到多早」，遇到上市日之前沒有資料時會自然停止。
    - 增量：由舊到新。游標是「已完成到多晚」，進度永遠連續，失敗也不會留下空洞。
    """
    if job.mode == SyncMode.INCREMENTAL.value:
        yield from iter_candle_pages_forward(
            provider, symbol, timeframe, start, end, resume_from=job.progress_cursor
        )
        return
    pages = iter_candle_pages(
        provider, symbol, timeframe, start, end, resume_before=job.progress_cursor
    )
    for page in pages:
        yield page, page[0].open_time


# ---- 合約規格 ----
def _sync_instrument(
    session: Session,
    provider: MarketDataProvider,
    job: DataSyncJob,
    symbol: TradingSymbol,
    now: datetime,
) -> None:
    spec = provider.fetch_instrument(symbol.symbol)
    apply_instrument_spec(symbol, spec, now)
    job.rows_fetched += 1
    job.rows_updated += 1


# ---- 資金費率 ----
def _sync_funding(
    session: Session,
    provider: MarketDataProvider,
    job: DataSyncJob,
    symbol: TradingSymbol,
    now: datetime,
) -> None:
    end = min(job.range_end, now) if job.range_end else now
    start = job.range_start
    cursor = min(end, job.progress_cursor) if job.progress_cursor else end

    while start is None or cursor > start:
        page = provider.fetch_funding_rates(symbol.symbol, end=cursor, limit=FUNDING_PAGE_SIZE)
        if not page:
            break
        in_range = [rate for rate in page if (start is None or rate.funding_time >= start)]
        job.rows_fetched += len(page)
        job.rows_inserted += upsert_funding_rates(
            session, job.symbol_id, in_range, source=provider.code
        )
        oldest = page[0].funding_time
        if oldest >= cursor:
            raise ProviderProtocolError("資金費率的分頁游標沒有前進")
        cursor = oldest
        job.progress_cursor = cursor
        session.commit()


# ---- 快照類資料 ----
def _sync_open_interest(
    session: Session,
    provider: MarketDataProvider,
    job: DataSyncJob,
    symbol: TradingSymbol,
    now: datetime,
) -> None:
    point = provider.fetch_open_interest(symbol.symbol)
    job.rows_fetched += 1
    job.rows_inserted += upsert_open_interest(session, job.symbol_id, [point], source=provider.code)


def _sync_order_book(
    session: Session,
    provider: MarketDataProvider,
    job: DataSyncJob,
    symbol: TradingSymbol,
    now: datetime,
) -> None:
    snapshot = provider.fetch_order_book(symbol.symbol, ORDER_BOOK_DEPTH)
    insert_order_book_snapshot(session, job.symbol_id, snapshot, source=provider.code)
    job.rows_fetched += 1
    job.rows_inserted += 1


_Handler = Callable[[Session, MarketDataProvider, DataSyncJob, TradingSymbol, datetime], None]
_HANDLERS: dict[SyncDataType, _Handler] = {
    SyncDataType.CANDLES: _sync_candles,
    SyncDataType.INSTRUMENT: _sync_instrument,
    SyncDataType.FUNDING_RATE: _sync_funding,
    SyncDataType.OPEN_INTEREST: _sync_open_interest,
    SyncDataType.ORDER_BOOK: _sync_order_book,
}
