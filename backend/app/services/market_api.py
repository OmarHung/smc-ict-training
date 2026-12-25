"""Market Data API 的應用層流程（async）。只做查詢與建立/派送工作，不直接呼叫交易所。"""

import asyncio
import logging
import time
import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.exchanges.registry import UnknownExchangeError, get_provider
from app.core.errors import AppError, NotFoundError
from app.core.timeframes import Timeframe
from app.models import DataQualityReport, DataSyncJob, Exchange, TradingSymbol
from app.repositories.market_data import candles_stmt, coverage_stmt, symbol_stmt, symbols_stmt
from app.schemas.market import (
    CandleOut,
    CapabilityOut,
    CoverageOut,
    QualityReportOut,
    SymbolOut,
    SyncJobOut,
    SyncRequest,
)
from app.services.audit import record_audit
from app.services.job_dispatch import JobDispatcher
from app.services.market_sync import JobStatus, SyncDataType, SyncMode, create_sync_job
from app.workers.market_tasks import RUN_SYNC_JOB_TASK

logger = logging.getLogger(__name__)

SYNC_AUDIT_ACTION = "market.sync.request"
DISPATCH_FAILED_MESSAGE = "無法派送到背景工作佇列"
# 資料涵蓋範圍要彙總整張 K 線表，而且不需要金鑰就能查詢：短暫快取，避免每個請求都重算
COVERAGE_CACHE_SECONDS = 15.0
_coverage_cache: tuple[float, list[CoverageOut]] | None = None


def clear_coverage_cache() -> None:
    global _coverage_cache
    _coverage_cache = None


def _symbol_out(symbol: TradingSymbol, exchange_code: str) -> SymbolOut:
    return SymbolOut(
        exchange=exchange_code,
        symbol=symbol.symbol,
        market_type=symbol.market_type,
        base_asset=symbol.base_asset,
        quote_asset=symbol.quote_asset,
        settle_asset=symbol.settle_asset,
        contract_value=symbol.contract_value,
        contract_value_currency=symbol.contract_value_currency,
        contract_multiplier=symbol.contract_multiplier,
        tick_size=symbol.tick_size,
        lot_size=symbol.lot_size,
        min_order_size=symbol.min_order_size,
        max_leverage=symbol.max_leverage,
        listed_at=symbol.listed_at,
        spec_synced_at=symbol.spec_synced_at,
        is_active=symbol.is_active,
    )


def _job_out(job: DataSyncJob, symbol: str, exchange_code: str) -> SyncJobOut:
    return SyncJobOut(
        id=job.id,
        exchange=exchange_code,
        symbol=symbol,
        data_type=job.data_type,
        timeframe=job.timeframe,
        mode=job.mode,
        status=job.status,
        range_start=job.range_start,
        range_end=job.range_end,
        progress_cursor=job.progress_cursor,
        rows_fetched=job.rows_fetched or 0,
        rows_inserted=job.rows_inserted or 0,
        rows_updated=job.rows_updated or 0,
        rows_rejected=job.rows_rejected or 0,
        attempts=job.attempts or 0,
        error_message=job.error_message,
        created_at=job.created_at,
        started_at=job.started_at,
        finished_at=job.finished_at,
    )


async def _require_symbol(db: AsyncSession, exchange_code: str, symbol: str) -> TradingSymbol:
    found = await db.scalar(symbol_stmt(exchange_code, symbol))
    if found is None:
        raise NotFoundError(f"找不到標的 {symbol}（交易所 {exchange_code}）")
    return found


def _require_supported_exchange(exchange_code: str) -> None:
    try:
        get_provider(exchange_code)
    except UnknownExchangeError as exc:
        raise NotFoundError(str(exc)) from exc


# ---- 查詢 ----
async def list_symbols(db: AsyncSession, exchange_code: str | None) -> list[SymbolOut]:
    rows = await db.execute(symbols_stmt(exchange_code))
    return [_symbol_out(symbol, code) for symbol, code in rows.all()]


async def get_candles(
    db: AsyncSession,
    *,
    exchange_code: str,
    symbol: str,
    timeframe: Timeframe,
    start: datetime | None,
    end: datetime | None,
    limit: int,
    include_unclosed: bool,
) -> list[CandleOut]:
    """回傳最多 `limit` 根 K 線（取區間內最新的），由舊到新排序。"""
    target = await _require_symbol(db, exchange_code, symbol)
    stmt = candles_stmt(
        target.id,
        timeframe,
        start=start,
        end=end,
        closed_only=not include_unclosed,
        limit=limit,
        newest_first=True,
    )
    rows = (await db.scalars(stmt)).all()
    return [CandleOut.model_validate(row) for row in reversed(rows)]


async def list_sync_jobs(
    db: AsyncSession, *, status: str | None, symbol: str | None, limit: int
) -> list[SyncJobOut]:
    stmt = (
        select(DataSyncJob, TradingSymbol.symbol, Exchange.code)
        .join(TradingSymbol, TradingSymbol.id == DataSyncJob.symbol_id)
        .join(Exchange, Exchange.id == TradingSymbol.exchange_id)
        .order_by(DataSyncJob.created_at.desc(), DataSyncJob.id)
        .limit(limit)
    )
    if status:
        stmt = stmt.where(DataSyncJob.status == status)
    if symbol:
        stmt = stmt.where(TradingSymbol.symbol == symbol)
    rows = await db.execute(stmt)
    return [_job_out(job, name, code) for job, name, code in rows.all()]


async def get_sync_job(db: AsyncSession, job_id: uuid.UUID) -> SyncJobOut:
    stmt = (
        select(DataSyncJob, TradingSymbol.symbol, Exchange.code)
        .join(TradingSymbol, TradingSymbol.id == DataSyncJob.symbol_id)
        .join(Exchange, Exchange.id == TradingSymbol.exchange_id)
        .where(DataSyncJob.id == job_id)
    )
    row = (await db.execute(stmt)).first()
    if row is None:
        raise NotFoundError(f"找不到同步工作 {job_id}")
    job, name, code = row
    return _job_out(job, name, code)


async def get_coverage(db: AsyncSession) -> list[CoverageOut]:
    """每個標的 × 時間框架的資料範圍；結果最多快取 `COVERAGE_CACHE_SECONDS` 秒。"""
    global _coverage_cache
    now = time.monotonic()
    if _coverage_cache is not None and _coverage_cache[0] > now:
        return _coverage_cache[1]
    rows = await db.execute(coverage_stmt())
    coverage = [CoverageOut.model_validate(row) for row in rows.all()]
    _coverage_cache = (now + COVERAGE_CACHE_SECONDS, coverage)
    return coverage


async def list_quality_reports(
    db: AsyncSession, *, symbol: str | None, timeframe: Timeframe | None, limit: int
) -> list[QualityReportOut]:
    stmt = (
        select(DataQualityReport, TradingSymbol.symbol, Exchange.code)
        .join(TradingSymbol, TradingSymbol.id == DataQualityReport.symbol_id)
        .join(Exchange, Exchange.id == TradingSymbol.exchange_id)
        .order_by(DataQualityReport.checked_at.desc(), DataQualityReport.id.desc())
        .limit(limit)
    )
    if symbol:
        stmt = stmt.where(TradingSymbol.symbol == symbol)
    if timeframe:
        stmt = stmt.where(DataQualityReport.timeframe == timeframe.value)
    rows = await db.execute(stmt)
    return [
        QualityReportOut(
            id=report.id,
            exchange=code,
            symbol=name,
            data_type=report.data_type,
            timeframe=report.timeframe,
            sync_job_id=report.sync_job_id,
            range_start=report.range_start,
            range_end=report.range_end,
            checked_at=report.checked_at,
            status=report.status,
            total_rows=report.total_rows,
            expected_rows=report.expected_rows,
            missing_count=report.missing_count,
            duplicate_count=report.duplicate_count,
            invalid_count=report.invalid_count,
            unclosed_count=report.unclosed_count,
            gaps=report.gaps,
            issues=report.issues,
        )
        for report, name, code in rows.all()
    ]


def list_capabilities(exchange_code: str) -> list[CapabilityOut]:
    _require_supported_exchange(exchange_code)
    capabilities = get_provider(exchange_code).capabilities()
    return [
        CapabilityOut(capability=capability.value, supported=info.supported, note=info.note)
        for capability, info in sorted(capabilities.items())
    ]


# ---- 建立同步工作 ----
def _plan_targets(request: SyncRequest) -> list[tuple[SyncDataType, Timeframe | None]]:
    """把請求展開成 (資料類型, 時間框架) 清單；只有 K 線需要時間框架。"""
    targets: list[tuple[SyncDataType, Timeframe | None]] = []
    for data_type in request.data_types:
        if data_type == SyncDataType.CANDLES:
            targets.extend((data_type, timeframe) for timeframe in request.timeframes)
        else:
            targets.append((data_type, None))
    return targets


_RANGED_DATA_TYPES = frozenset({SyncDataType.CANDLES, SyncDataType.FUNDING_RATE})


def _job_mode(request: SyncRequest, data_type: SyncDataType) -> SyncMode:
    """合約規格、未平倉量快照、委託簿沒有時間區間，固定為 snapshot。"""
    return request.mode if data_type in _RANGED_DATA_TYPES else SyncMode.SNAPSHOT


async def request_sync(
    db: AsyncSession,
    request: SyncRequest,
    *,
    exchange_code: str,
    actor: str,
    request_ip: str | None,
    dispatch: JobDispatcher,
) -> list[SyncJobOut]:
    """驗證 → 建立工作並寫入稽核紀錄（同一個交易）→ 派送給 worker。"""
    _require_supported_exchange(exchange_code)
    symbols = [await _require_symbol(db, exchange_code, name) for name in request.symbols]

    created: list[tuple[DataSyncJob, str]] = []
    for symbol in symbols:
        for data_type, timeframe in _plan_targets(request):
            mode = _job_mode(request, data_type)
            ranged = mode != SyncMode.SNAPSHOT
            job = await db.run_sync(
                lambda session, s=symbol, d=data_type, t=timeframe, m=mode, r=ranged: (
                    create_sync_job(
                        session,
                        symbol_id=s.id,
                        data_type=d,
                        mode=m,
                        timeframe=t,
                        range_start=request.start if r else None,
                        range_end=request.end if r else None,
                        requested_by=actor,
                    )
                )
            )
            created.append((job, symbol.symbol))

    record_audit(
        db,
        actor=actor,
        action=SYNC_AUDIT_ACTION,
        target_type="data_sync_job",
        request_ip=request_ip,
        detail={
            "exchange": exchange_code,
            "symbols": request.symbols,
            "timeframes": [timeframe.value for timeframe in request.timeframes],
            "data_types": [data_type.value for data_type in request.data_types],
            "mode": request.mode.value,
            "start": request.start.isoformat() if request.start else None,
            "end": request.end.isoformat() if request.end else None,
            "job_ids": [str(job.id) for job, _ in created],
        },
    )
    await db.commit()  # worker 必須看得到 job 才能派送

    await _dispatch_all(db, [job for job, _ in created], dispatch)
    return [_job_out(job, name, exchange_code) for job, name in created]


async def _dispatch_all(db: AsyncSession, jobs: list[DataSyncJob], dispatch: JobDispatcher) -> None:
    """依序派送。派送失敗的工作會被標記為 failed，並回報 503，而不是假裝已經排入佇列。

    第一次失敗後就不再嘗試其餘的工作：佇列連不上時每次嘗試都要等到逾時，
    逐一嘗試會讓請求卡住很久，期間的工作又都停在 pending。
    """
    failed: list[DataSyncJob] = []
    for index, job in enumerate(jobs):
        try:
            job.task_id = await asyncio.to_thread(dispatch, RUN_SYNC_JOB_TASK, str(job.id))
        except Exception as exc:
            # 例外訊息可能含有佇列的連線字串，只記錄類別名稱
            logger.error("無法派送同步工作 %s：%s", job.id, type(exc).__name__)
            failed = jobs[index:]
            break
    for job in failed:
        job.status = JobStatus.FAILED.value
        job.error_message = DISPATCH_FAILED_MESSAGE
    await db.commit()
    if failed:
        raise AppError(
            "DISPATCH_FAILED",
            f"{len(failed)} 個同步工作無法派送到背景工作佇列（請確認 Redis 與 worker 狀態）",
            status_code=503,
        )
