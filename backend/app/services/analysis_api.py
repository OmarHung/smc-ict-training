"""Analysis API 的應用層流程（async）。只做查詢與建立/派送分析，不在 API 行程內執行規則引擎。"""

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Generic, TypeVar

from fastapi import status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, NotFoundError
from app.core.jobs import JobStatus
from app.core.timeframes import Timeframe
from app.models import (
    AnalysisRun,
    DisplacementRecord,
    Exchange,
    FairValueGapRecord,
    LiquidityEventRecord,
    LiquidityZoneRecord,
    MarketStructureRecord,
    OpeningPriceRecord,
    OrderBlockRecord,
    PremiumDiscountZoneRecord,
    SwingPointRecord,
    TradingSessionRecord,
    TradingSymbol,
)
from app.modules.smc.config import SmcConfig
from app.modules.smc.config_io import config_from_dict
from app.modules.smc.multi_timeframe import combine_bias
from app.modules.smc.types import liquidity_status_at, zone_status_at
from app.repositories.analysis import (
    ResultWindow,
    closed_candle_count_stmt,
    events_stmt,
    latest_succeeded_run_stmt,
    liquidity_levels_stmt,
    newest_rows,
    zones_stmt,
)
from app.repositories.market_data import symbol_stmt
from app.schemas.analysis import (
    AnalysisRequest,
    AnalysisRunDetailOut,
    AnalysisRunOut,
    DealingRangeOut,
    DisplacementOut,
    LiquidityEventOut,
    LiquidityLevelOut,
    LiquidityOut,
    OpeningPriceOut,
    SessionOut,
    SessionsOut,
    SnapshotOut,
    SnapshotTimeframeOut,
    StructureBreakOut,
    StructureOut,
    SwingOut,
    ZoneOut,
)
from app.services.analysis_run import create_analysis_run
from app.services.audit import record_audit
from app.services.job_dispatch import JobDispatcher, dispatch_all
from app.services.job_runner import reopen_if_stopped
from app.workers.analysis_tasks import RUN_ANALYSIS_TASK

ANALYSIS_AUDIT_ACTION = "analysis.run.request"
RETRY_AUDIT_ACTION = "analysis.run.retry"
# 404 的 `details.reason`：標的存在，但還沒有任何完成的分析（與「標的不存在」區分）
NO_COMPLETED_ANALYSIS = {"reason": "NO_COMPLETED_ANALYSIS"}
UNPROCESSABLE = status.HTTP_422_UNPROCESSABLE_CONTENT


T = TypeVar("T")


@dataclass(frozen=True, slots=True)
class Page(Generic[T]):
    """一次結果查詢的內容，以及它有沒有被筆數上限截斷。"""

    data: T
    truncated: bool


@dataclass(frozen=True, slots=True)
class RunContext:
    """查詢結果時所依據的那一次分析。"""

    run: AnalysisRun
    symbol: str
    exchange_code: str


def _run_fields(run: AnalysisRun, symbol: str, exchange_code: str) -> dict[str, Any]:
    return {
        "id": run.id,
        "exchange": exchange_code,
        "symbol": symbol,
        "timeframe": run.timeframe,
        "status": run.status,
        "range_start": run.range_start,
        "range_end": run.range_end,
        "rule_version": run.rule_version,
        "config_fingerprint": run.config_fingerprint,
        "bars_processed": run.bars_processed or 0,
        "first_bar_time": run.first_bar_time,
        "last_bar_time": run.last_bar_time,
        "analysed_until": run.analysed_until,
        "missing_bars": run.missing_bars or 0,
        "input_checksum": run.input_checksum,
        "result_counts": run.result_counts,
        "summary": run.summary,
        "attempts": run.attempts or 0,
        "error_message": run.error_message,
        "created_at": run.created_at,
        "started_at": run.started_at,
        "finished_at": run.finished_at,
    }


async def _require_symbol(db: AsyncSession, exchange_code: str, symbol: str) -> TradingSymbol:
    found = await db.scalar(symbol_stmt(exchange_code, symbol))
    if found is None:
        raise NotFoundError(f"找不到標的 {symbol}（交易所 {exchange_code}）")
    return found


def _parse_config(settings: dict[str, Any] | None) -> SmcConfig:
    try:
        return config_from_dict(settings or {})
    except ValueError as exc:
        raise AppError("VALIDATION_ERROR", str(exc), status_code=UNPROCESSABLE) from exc


# ---- 建立分析 ----
async def _require_candles(
    db: AsyncSession, symbol: TradingSymbol, request: AnalysisRequest, max_bars: int
) -> None:
    """每個時間框架在範圍內都要有已收盤的 K 線，而且不超過單次分析的上限。"""
    for timeframe in request.timeframes:
        stmt = closed_candle_count_stmt(symbol.id, timeframe, request.start, request.end)
        count = await db.scalar(stmt) or 0
        target = f"{symbol.symbol} {timeframe.value}"
        if count == 0:
            raise AppError(
                "NO_CANDLES",
                f"{target} 在指定的範圍內沒有已收盤的 K 線，請先同步市場資料",
                status_code=UNPROCESSABLE,
            )
        if count > max_bars:
            raise AppError(
                "TOO_MANY_BARS",
                f"{target} 在範圍內有 {count} 根 K 線，超過單次分析的上限 {max_bars} 根，"
                "請縮小時間範圍",
                status_code=UNPROCESSABLE,
            )


async def request_analysis(
    db: AsyncSession,
    request: AnalysisRequest,
    *,
    exchange_code: str,
    actor: str,
    request_ip: str | None,
    dispatch: JobDispatcher,
    max_bars: int,
) -> list[AnalysisRunOut]:
    """驗證 → 建立分析並寫入稽核紀錄（同一個交易）→ 派送給 worker。"""
    symbol = await _require_symbol(db, exchange_code, request.symbol)
    config = _parse_config(request.config)
    await _require_candles(db, symbol, request, max_bars)

    runs: list[AnalysisRun] = []
    for timeframe in request.timeframes:
        run = await db.run_sync(
            lambda session, t=timeframe: create_analysis_run(
                session,
                symbol_id=symbol.id,
                timeframe=t,
                config=config,
                requested_by=actor,
                range_start=request.start,
                range_end=request.end,
            )
        )
        runs.append(run)

    record_audit(
        db,
        actor=actor,
        action=ANALYSIS_AUDIT_ACTION,
        target_type="analysis_run",
        request_ip=request_ip,
        detail={
            "exchange": exchange_code,
            "symbol": symbol.symbol,
            "timeframes": [timeframe.value for timeframe in request.timeframes],
            "start": request.start.isoformat() if request.start else None,
            "end": request.end.isoformat() if request.end else None,
            "config_fingerprint": config.fingerprint(),
            "run_ids": [str(run.id) for run in runs],
        },
    )
    await db.commit()  # worker 必須看得到分析紀錄才能派送

    await dispatch_all(db, runs, RUN_ANALYSIS_TASK, dispatch, description="分析")
    return [AnalysisRunOut(**_run_fields(run, symbol.symbol, exchange_code)) for run in runs]


async def retry_analysis(
    db: AsyncSession,
    run_id: uuid.UUID,
    *,
    actor: str,
    request_ip: str | None,
    dispatch: JobDispatcher,
) -> AnalysisRunOut:
    """把沒有完成的分析再交給 worker 一次。

    - failed：改回 pending、清掉錯誤訊息，再派送。
    - running 但沒有執行者（worker 在中途停止、還沒重啟）：同樣改回 pending 再派送，
      worker 重啟時才不會先把它標成失敗、讓這次重試落空。
    - pending，或真的還在執行中：只重新派送，狀態交給 worker 決定（同一個分析同時只會有
      一個執行者；還在執行中的話，這次派送會被略過）。
      多送的訊息不會造成重複執行：worker 只執行還沒結束的分析。
    - succeeded：結果已經存在，不能重新執行；想用別的設定或範圍，請建立新的分析。
    """
    row = (
        await db.execute(
            _runs_stmt().where(AnalysisRun.id == run_id).with_for_update(of=AnalysisRun)
        )
    ).first()
    if row is None:
        raise NotFoundError(f"找不到分析 {run_id}")
    run, symbol, exchange_code = row
    previous_status = run.status
    if previous_status == JobStatus.SUCCEEDED.value:
        raise AppError(
            "RUN_ALREADY_SUCCEEDED",
            f"分析 {run_id} 已經完成，不需要重新執行；要改用別的設定或範圍，請建立新的分析",
            status_code=status.HTTP_409_CONFLICT,
        )
    audit_detail = await reopen_if_stopped(db, run)
    record_audit(
        db,
        actor=actor,
        action=RETRY_AUDIT_ACTION,
        target_type="analysis_run",
        target_id=str(run.id),
        request_ip=request_ip,
        detail=audit_detail,
    )
    await db.commit()

    await dispatch_all(db, [run], RUN_ANALYSIS_TASK, dispatch, description="分析")
    return AnalysisRunOut(**_run_fields(run, symbol, exchange_code))


# ---- 分析紀錄 ----
def _runs_stmt() -> Any:
    return (
        select(AnalysisRun, TradingSymbol.symbol, Exchange.code)
        .join(TradingSymbol, TradingSymbol.id == AnalysisRun.symbol_id)
        .join(Exchange, Exchange.id == TradingSymbol.exchange_id)
    )


async def list_runs(
    db: AsyncSession,
    *,
    symbol: str | None,
    timeframe: Timeframe | None,
    run_status: JobStatus | None,
    limit: int,
) -> list[AnalysisRunOut]:
    stmt = _runs_stmt().order_by(AnalysisRun.created_at.desc(), AnalysisRun.id).limit(limit)
    if symbol:
        stmt = stmt.where(TradingSymbol.symbol == symbol)
    if timeframe:
        stmt = stmt.where(AnalysisRun.timeframe == timeframe.value)
    if run_status:
        stmt = stmt.where(AnalysisRun.status == run_status.value)
    rows = await db.execute(stmt)
    return [AnalysisRunOut(**_run_fields(run, name, code)) for run, name, code in rows.all()]


async def get_run(db: AsyncSession, run_id: uuid.UUID) -> AnalysisRunDetailOut:
    row = (await db.execute(_runs_stmt().where(AnalysisRun.id == run_id))).first()
    if row is None:
        raise NotFoundError(f"找不到分析 {run_id}")
    run, name, code = row
    return AnalysisRunDetailOut(**_run_fields(run, name, code), config=run.config)


async def resolve_run(
    db: AsyncSession,
    *,
    exchange_code: str,
    symbol: str,
    timeframe: Timeframe,
    run_id: uuid.UUID | None,
) -> RunContext:
    """決定要讀哪一次分析的結果：指定的那一次，或這個標的 × 時間框架最新完成的一次。"""
    target = await _require_symbol(db, exchange_code, symbol)
    if run_id is None:
        latest = await db.scalar(latest_succeeded_run_stmt(target.id, timeframe))
        if latest is None:
            raise NotFoundError(
                f"{symbol} {timeframe.value} 尚未有完成的分析，請先以 POST /analysis/run 建立",
                details=NO_COMPLETED_ANALYSIS,
            )
        return RunContext(latest, symbol, exchange_code)

    run = await db.get(AnalysisRun, run_id)
    if run is None or run.symbol_id != target.id or run.timeframe != timeframe.value:
        raise NotFoundError(f"找不到 {symbol} {timeframe.value} 的分析 {run_id}")
    if run.status != JobStatus.SUCCEEDED.value:
        raise AppError(
            "RUN_NOT_READY",
            f"分析 {run_id} 的狀態是 {run.status}，沒有可用的結果",
            status_code=status.HTTP_409_CONFLICT,
        )
    return RunContext(run, symbol, exchange_code)


def effective_as_of(run: AnalysisRun, window: ResultWindow) -> datetime | None:
    """回傳內容所代表的時刻：不會晚於這次分析的最後一根 K 線收盤。"""
    if window.as_of is None or run.analysed_until is None:
        return run.analysed_until
    return min(window.as_of, run.analysed_until)


def result_meta(context: RunContext, window: ResultWindow, *, truncated: bool) -> dict[str, Any]:
    """`truncated`：有更舊的結果因為 `limit` 沒有回傳（回傳的是最新的幾筆）。"""
    run = context.run
    return {
        "run_id": run.id,
        "exchange": context.exchange_code,
        "symbol": context.symbol,
        "timeframe": run.timeframe,
        "rule_version": run.rule_version,
        "config_fingerprint": run.config_fingerprint,
        "analysed_until": run.analysed_until,
        "as_of": effective_as_of(run, window),
        "truncated": truncated,
    }


# ---- 分析結果 ----
async def _rows(db: AsyncSession, stmt: Any, limit: int) -> tuple[list[Any], bool]:
    """（由舊到新的最新 `limit` 筆, 是否被截斷）。"""
    return newest_rows((await db.scalars(stmt)).all(), limit)


def _known(moment: datetime | None, as_of: datetime | None) -> datetime | None:
    """在 `as_of` 當下還沒發生的事不顯示。"""
    if moment is None or (as_of is not None and moment > as_of):
        return None
    return moment


def _zone_out(row: Any, as_of: datetime | None, is_final: bool) -> ZoneOut:
    if as_of is None:
        zone_status = row.status
    else:
        found = zone_status_at(
            as_of,
            created_at=row.confirmed_at,
            mitigated_at=row.mitigated_at,
            invalidated_at=row.invalidated_at,
            expired_at=row.expired_at,
        )
        zone_status = found.value if found else row.status
    return ZoneOut(
        id=row.zone_id,
        kind=row.kind,
        direction=row.direction,
        top=row.top,
        bottom=row.bottom,
        midpoint=(row.top + row.bottom) / 2,
        invalidation_price=row.invalidation_price,
        candle_time=row.candle_time,
        confirmed_at=row.confirmed_at,
        status=zone_status,
        fill_ratio=row.fill_ratio if is_final else None,
        mitigated_at=_known(row.mitigated_at, as_of),
        filled_at=_known(row.filled_at, as_of),
        invalidated_at=_known(row.invalidated_at, as_of),
        expired_at=_known(row.expired_at, as_of),
        origin_zone_id=row.origin_zone_id,
        with_displacement=row.with_displacement,
        scope=getattr(row, "scope", None),
        break_kind=getattr(row, "break_kind", None),
        with_fvg=getattr(row, "with_fvg", None),
    )


def _level_out(row: LiquidityZoneRecord, as_of: datetime | None) -> LiquidityLevelOut:
    if as_of is None:
        level_status = row.status
    else:
        found = liquidity_status_at(
            as_of, created_at=row.confirmed_at, raided_at=row.raided_at, swept_at=row.swept_at
        )
        level_status = found.value if found else row.status
    return LiquidityLevelOut(
        id=row.level_id,
        side=row.side,
        kind=row.kind,
        price=row.price,
        upper=row.upper,
        lower=row.lower,
        label=row.label,
        touches=row.touches,
        scope=row.scope,
        candle_time=row.candle_time,
        confirmed_at=row.confirmed_at,
        status=level_status,
        raided_at=_known(row.raided_at, as_of),
        swept_at=_known(row.swept_at, as_of),
    )


async def get_structure(
    db: AsyncSession, run: AnalysisRun, window: ResultWindow
) -> Page[StructureOut]:
    limit = window.limit
    swings, more_swings = await _rows(db, events_stmt(SwingPointRecord, run.id, window), limit)
    breaks, more_breaks = await _rows(db, events_stmt(MarketStructureRecord, run.id, window), limit)
    displacements, more_displacements = await _rows(
        db, events_stmt(DisplacementRecord, run.id, window), limit
    )
    data = StructureOut(
        swings=[SwingOut.model_validate(row) for row in swings],
        breaks=[StructureBreakOut.model_validate(row) for row in breaks],
        displacements=[DisplacementOut.model_validate(row) for row in displacements],
    )
    return Page(data, more_swings or more_breaks or more_displacements)


async def _get_zones(
    db: AsyncSession, model: Any, run: AnalysisRun, window: ResultWindow
) -> Page[list[ZoneOut]]:
    as_of = window.as_of
    # 深入比例沒有對應的時間：只有在查詢「分析結束時」的狀態時才提供
    is_final = as_of is None or (run.analysed_until is not None and as_of >= run.analysed_until)
    rows, truncated = await _rows(db, zones_stmt(model, run.id, window), window.limit)
    return Page([_zone_out(row, as_of, is_final) for row in rows], truncated)


async def get_fair_value_gaps(
    db: AsyncSession, run: AnalysisRun, window: ResultWindow
) -> Page[list[ZoneOut]]:
    return await _get_zones(db, FairValueGapRecord, run, window)


async def get_order_blocks(
    db: AsyncSession, run: AnalysisRun, window: ResultWindow
) -> Page[list[ZoneOut]]:
    return await _get_zones(db, OrderBlockRecord, run, window)


async def get_liquidity(
    db: AsyncSession, run: AnalysisRun, window: ResultWindow
) -> Page[LiquidityOut]:
    limit = window.limit
    levels, more_levels = await _rows(db, liquidity_levels_stmt(run.id, window), limit)
    events, more_events = await _rows(db, events_stmt(LiquidityEventRecord, run.id, window), limit)
    data = LiquidityOut(
        levels=[_level_out(row, window.as_of) for row in levels],
        events=[LiquidityEventOut.model_validate(row) for row in events],
    )
    return Page(data, more_levels or more_events)


async def get_dealing_ranges(
    db: AsyncSession, run: AnalysisRun, window: ResultWindow
) -> Page[list[DealingRangeOut]]:
    rows, truncated = await _rows(
        db, events_stmt(PremiumDiscountZoneRecord, run.id, window), window.limit
    )
    return Page([DealingRangeOut.model_validate(row) for row in rows], truncated)


async def get_sessions(
    db: AsyncSession, run: AnalysisRun, window: ResultWindow
) -> Page[SessionsOut]:
    limit = window.limit
    sessions, more_sessions = await _rows(
        db, events_stmt(TradingSessionRecord, run.id, window), limit
    )
    opens, more_opens = await _rows(db, events_stmt(OpeningPriceRecord, run.id, window), limit)
    data = SessionsOut(
        sessions=[SessionOut.model_validate(row) for row in sessions],
        opens=[OpeningPriceOut.model_validate(row) for row in opens],
    )
    return Page(data, more_sessions or more_opens)


async def get_snapshot(
    db: AsyncSession,
    *,
    exchange_code: str,
    symbol: str,
    bias_timeframes: list[Timeframe] | None,
) -> SnapshotOut:
    """每個時間框架取最新一次完成的分析的摘要；`market_bias` 預設以最大的時間框架為準。"""
    target = await _require_symbol(db, exchange_code, symbol)
    runs: dict[Timeframe, AnalysisRun] = {}
    for timeframe in sorted(Timeframe, key=lambda item: item.delta):
        run = await db.scalar(latest_succeeded_run_stmt(target.id, timeframe))
        if run is not None and run.summary is not None:
            runs[timeframe] = run
    if not runs:
        raise NotFoundError(
            f"{symbol} 尚未有完成的分析，請先以 POST /analysis/run 建立",
            details=NO_COMPLETED_ANALYSIS,
        )

    chosen = bias_timeframes or [max(runs, key=lambda item: item.delta)]
    missing = [timeframe.value for timeframe in chosen if timeframe not in runs]
    if missing:
        raise AppError(
            "VALIDATION_ERROR",
            f"指定的時間框架沒有完成的分析：{', '.join(missing)}",
            status_code=UNPROCESSABLE,
        )
    return SnapshotOut(
        symbol=symbol,
        timestamp=max(run.analysed_until for run in runs.values() if run.analysed_until),
        market_bias=combine_bias(
            [(runs[timeframe].summary or {}).get("bias") for timeframe in chosen]
        ),
        bias_timeframes=[timeframe.value for timeframe in chosen],
        timeframes={
            timeframe.value: SnapshotTimeframeOut(run_id=run.id, **(run.summary or {}))
            for timeframe, run in runs.items()
        },
    )
