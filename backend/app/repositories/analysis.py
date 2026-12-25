"""分析用的資料存取：讀取已收盤的 K 線（給規則引擎），以及查詢分析結果。"""

import uuid
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import ColumnElement, Select, func, or_, select
from sqlalchemy.orm import Session

from app.core.jobs import JobStatus
from app.core.timeframes import Timeframe
from app.models import AnalysisRun, LiquidityZoneRecord, MarketCandle
from app.modules.smc.types import Bar

BAR_CHUNK_SIZE = 5000


def _closed_candle_filters(
    symbol_id: int, timeframe: Timeframe, start: datetime | None, end: datetime | None
) -> list[ColumnElement[bool]]:
    """開盤時間落在 [start, end) 的已收盤 K 線。尚未收盤的 K 線永遠不會被分析。"""
    filters: list[ColumnElement[bool]] = [
        MarketCandle.symbol_id == symbol_id,
        MarketCandle.timeframe == timeframe.value,
        MarketCandle.is_closed.is_(True),
    ]
    if start is not None:
        filters.append(MarketCandle.open_time >= start)
    if end is not None:
        filters.append(MarketCandle.open_time < end)
    return filters


def closed_candle_count_stmt(
    symbol_id: int, timeframe: Timeframe, start: datetime | None, end: datetime | None
) -> Select[tuple[int]]:
    filters = _closed_candle_filters(symbol_id, timeframe, start, end)
    return select(func.count()).select_from(MarketCandle).where(*filters)


def iter_closed_bars(
    session: Session,
    symbol_id: int,
    timeframe: Timeframe,
    *,
    start: datetime | None,
    end: datetime | None,
    chunk_size: int = BAR_CHUNK_SIZE,
) -> Iterator[Bar]:
    """由舊到新逐批讀取已收盤的 K 線，不會一次把整段資料載入記憶體。"""
    columns: tuple[Any, ...] = (
        MarketCandle.open_time,
        MarketCandle.close_time,
        MarketCandle.open,
        MarketCandle.high,
        MarketCandle.low,
        MarketCandle.close,
        MarketCandle.volume,
    )
    filters = _closed_candle_filters(symbol_id, timeframe, start, end)
    after: datetime | None = None
    while True:
        stmt = select(*columns).where(*filters)
        if after is not None:
            stmt = stmt.where(MarketCandle.open_time > after)
        rows = session.execute(stmt.order_by(MarketCandle.open_time).limit(chunk_size)).all()
        for row in rows:
            yield Bar(*row)
        if len(rows) < chunk_size:
            return
        after = rows[-1].open_time


def bar_signature(bar: Bar) -> bytes:
    """一根 K 線的內容，用來計算「這次用了哪些資料」的雜湊。"""
    values = (bar.open, bar.high, bar.low, bar.close, bar.volume)
    return f"{bar.open_time.isoformat()}|{'|'.join(repr(value) for value in values)}\n".encode()


# ---- 查詢分析結果 ----
@dataclass(frozen=True, slots=True)
class ResultWindow:
    """查詢結果的條件。

    - 事件型的結果（Swing、結構突破、流動性事件…）：`confirmed_at` 落在 [start, end)。
    - 有生命週期的結果（價格區域、流動性價位）：在 [start, end) 期間存在過，
      也就是建立時間 < end，而且在 start 之前還沒有結束（失效、過期或被取走）。
    - `as_of`：只看那個時刻已經確認的結果。
    - `open_only`：只留在 `as_of`（省略時為分析結束時）仍然有效的區域 / 尚未被取走的價位。

    `start` 不可以晚於 `as_of`：視窗從 `as_of` 之後才開始時，「哪些項目在視窗內還存在」
    取決於 `as_of` 之後才發生的事（它們何時失效、何時被取走），等於透露了未來。
    """

    start: datetime | None = None
    end: datetime | None = None
    as_of: datetime | None = None
    limit: int = 500
    open_only: bool = False

    def __post_init__(self) -> None:
        if self.limit < 1:
            raise ValueError("limit 必須 >= 1")
        if self.start is not None and self.as_of is not None and self.start > self.as_of:
            raise ValueError("start 不可晚於 as_of：視窗不能從 as_of 之後才開始")


def latest_succeeded_run_stmt(symbol_id: int, timeframe: Timeframe) -> Select[tuple[AnalysisRun]]:
    return (
        select(AnalysisRun)
        .where(
            AnalysisRun.symbol_id == symbol_id,
            AnalysisRun.timeframe == timeframe.value,
            AnalysisRun.status == JobStatus.SUCCEEDED.value,
        )
        .order_by(AnalysisRun.finished_at.desc(), AnalysisRun.created_at.desc())
        .limit(1)
    )


def _newest(stmt: Select[Any], model: Any, limit: int) -> Select[Any]:
    """最新的 `limit` 筆，另外多取一筆讓呼叫端知道結果有沒有被截斷（見 `newest_rows`）。"""
    return stmt.order_by(model.confirmed_at.desc(), model.id.desc()).limit(limit + 1)


def newest_rows(rows: Sequence[Any], limit: int) -> tuple[list[Any], bool]:
    """把查詢結果整理成（由舊到新的最新 `limit` 筆, 是否還有更舊的沒有回傳）。"""
    return list(reversed(rows[:limit])), len(rows) > limit


def events_stmt(model: Any, run_id: uuid.UUID, window: ResultWindow) -> Select[Any]:
    stmt = select(model).where(model.run_id == run_id)
    if window.start is not None:
        stmt = stmt.where(model.confirmed_at >= window.start)
    if window.end is not None:
        stmt = stmt.where(model.confirmed_at < window.end)
    if window.as_of is not None:
        stmt = stmt.where(model.confirmed_at <= window.as_of)
    return _newest(stmt, model, window.limit)


def _lifecycle_stmt(
    model: Any, ended_at: ColumnElement[Any], run_id: uuid.UUID, window: ResultWindow
) -> Select[Any]:
    stmt = select(model).where(model.run_id == run_id)
    if window.end is not None:
        stmt = stmt.where(model.confirmed_at < window.end)
    if window.as_of is not None:
        stmt = stmt.where(model.confirmed_at <= window.as_of)
    if window.start is not None:
        stmt = stmt.where(or_(ended_at.is_(None), ended_at >= window.start))
    if window.open_only:
        still_open = ended_at.is_(None)
        if window.as_of is not None:
            still_open = or_(still_open, ended_at > window.as_of)
        stmt = stmt.where(still_open)
    return _newest(stmt, model, window.limit)


def zones_stmt(model: Any, run_id: uuid.UUID, window: ResultWindow) -> Select[Any]:
    """`model` 是 `FairValueGapRecord` 或 `OrderBlockRecord`。失效與過期都算結束。"""
    ended_at = func.coalesce(model.invalidated_at, model.expired_at)
    return _lifecycle_stmt(model, ended_at, run_id, window)


def liquidity_levels_stmt(run_id: uuid.UUID, window: ResultWindow) -> Select[Any]:
    """價位被越過（Raid）就算結束；Sweep 一定發生在 Raid 之後。"""
    return _lifecycle_stmt(LiquidityZoneRecord, LiquidityZoneRecord.raided_at, run_id, window)
