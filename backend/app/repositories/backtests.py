"""回測的資料存取：儲存結果時的寫入，以及回測工作、結果、交易、權益曲線與分組績效的查詢。

寫入都發生在呼叫端的交易裡：這裡不 commit，回測失敗時整批內容會一起 rollback。
"""

import uuid
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Select, func, insert, select
from sqlalchemy.orm import Session, defer

from app.core.jobs import JobStatus
from app.models import (
    BacktestEquityPoint,
    BacktestJob,
    BacktestMetric,
    BacktestResult,
    BacktestTrade,
)

BATCH_SIZE = 1000
# 清單用不到的大欄位
_JOB_DETAIL_COLUMNS = (BacktestJob.spec, BacktestJob.source_data)
_RESULT_DETAIL_COLUMNS = (BacktestResult.metrics, BacktestResult.comparison)
_TRADE_DETAIL_COLUMNS = (BacktestTrade.setup, BacktestTrade.fills)


def _batches(rows: Sequence[Mapping[str, Any]]) -> Iterator[Sequence[Mapping[str, Any]]]:
    for start in range(0, len(rows), BATCH_SIZE):
        yield rows[start : start + BATCH_SIZE]


# ---- 寫入 ----
def write_rows(session: Session, model: type[Any], rows: Sequence[Mapping[str, Any]]) -> None:
    """分批寫入一張表（交易、權益曲線或分組績效）。"""
    for batch in _batches(rows):
        session.execute(insert(model), list(batch))


# ---- 查詢 ----
def jobs_stmt(*, with_detail: bool = False) -> Select[tuple[BacktestJob]]:
    """回測工作，最新的在前。清單不讀完整的設定與資料摘要。"""
    stmt = select(BacktestJob).order_by(BacktestJob.created_at.desc(), BacktestJob.id.desc())
    if with_detail:
        return stmt
    return stmt.options(*(defer(column) for column in _JOB_DETAIL_COLUMNS))


def active_job_count_stmt() -> Select[tuple[int]]:
    """還沒有結束（等待中或執行中）的回測數量。"""
    active = (JobStatus.PENDING.value, JobStatus.RUNNING.value)
    return select(func.count()).select_from(BacktestJob).where(BacktestJob.status.in_(active))


def results_stmt(
    job_ids: Sequence[uuid.UUID], *, with_detail: bool = False
) -> Select[tuple[BacktestResult]]:
    """這些回測的每一個策略的結果，依工作與策略的順序排列（基準在最前面）。"""
    stmt = (
        select(BacktestResult)
        .where(BacktestResult.job_id.in_(job_ids))
        .order_by(BacktestResult.job_id, BacktestResult.position)
    )
    if with_detail:
        return stmt
    return stmt.options(*(defer(column) for column in _RESULT_DETAIL_COLUMNS))


def result_stmt(job_id: uuid.UUID, variant: str) -> Select[tuple[BacktestResult]]:
    return select(BacktestResult).where(
        BacktestResult.job_id == job_id, BacktestResult.variant == variant
    )


@dataclass(frozen=True, slots=True)
class TradeFilter:
    symbol: str | None = None
    direction: str | None = None
    definition: str | None = None
    exit_reason: str | None = None
    is_win: bool | None = None

    def conditions(self) -> list[Any]:
        found: list[Any] = []
        for column, value in (
            (BacktestTrade.symbol, self.symbol),
            (BacktestTrade.direction, self.direction),
            (BacktestTrade.definition, self.definition),
            (BacktestTrade.exit_reason, self.exit_reason),
        ):
            if value is not None:
                found.append(column == value)
        if self.is_win is not None:
            found.append(BacktestTrade.net_pnl > 0 if self.is_win else BacktestTrade.net_pnl <= 0)
        return found


def trades_stmt(
    result_id: uuid.UUID, filters: TradeFilter, *, with_detail: bool = False
) -> Select[tuple[BacktestTrade]]:
    """一個策略的交易，依出場的先後。清單不讀每一筆的 Setup 內容與成交明細。"""
    stmt = (
        select(BacktestTrade)
        .where(BacktestTrade.result_id == result_id, *filters.conditions())
        .order_by(BacktestTrade.sequence)
    )
    if with_detail:
        return stmt
    return stmt.options(*(defer(column) for column in _TRADE_DETAIL_COLUMNS))


def trade_count_stmt(result_id: uuid.UUID, filters: TradeFilter) -> Select[tuple[int]]:
    return (
        select(func.count())
        .select_from(BacktestTrade)
        .where(BacktestTrade.result_id == result_id, *filters.conditions())
    )


def trade_stmt(result_id: uuid.UUID, sequence: int) -> Select[tuple[BacktestTrade]]:
    return select(BacktestTrade).where(
        BacktestTrade.result_id == result_id, BacktestTrade.sequence == sequence
    )


def equity_stmt(result_id: uuid.UUID) -> Select[tuple[BacktestEquityPoint]]:
    return (
        select(BacktestEquityPoint)
        .where(BacktestEquityPoint.result_id == result_id)
        .order_by(BacktestEquityPoint.time)
    )


def metrics_stmt(result_id: uuid.UUID, dimension: str | None) -> Select[tuple[BacktestMetric]]:
    stmt = (
        select(BacktestMetric)
        .where(BacktestMetric.result_id == result_id)
        .order_by(BacktestMetric.dimension, BacktestMetric.key)
    )
    if dimension is not None:
        stmt = stmt.where(BacktestMetric.dimension == dimension)
    return stmt
