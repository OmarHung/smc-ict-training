"""模擬交易的資料存取：帳本的寫入，以及帳戶、訊號、進場單、部位、交易明細與權益的查詢。

寫入都發生在呼叫端的交易裡：這裡不 commit。
"""

import uuid
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import Select, delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session, defer

from app.core.timeframes import Timeframe
from app.models import (
    FundingRateRecord,
    StrategyVersion,
    TradingAccount,
    TradingEquityPoint,
    TradingOrder,
    TradingPosition,
    TradingSignal,
    TradingStrategy,
    TradingTransaction,
)
from app.repositories.backtests import write_rows
from app.repositories.market_data import latest_candle_open_time

ACTIVE_STATUSES = ("running", "stopping")
_KEY_COLUMNS = ("account_id", "setup_id")
# 清單用不到的大欄位
_ACCOUNT_DETAIL_COLUMNS = (
    TradingAccount.snapshot,
    TradingAccount.performance,
    TradingAccount.source_data,
    TradingAccount.warnings,
)
_SIGNAL_DETAIL_COLUMNS = (
    TradingSignal.checks,
    TradingSignal.risk_checks,
    TradingSignal.setup,
    TradingSignal.features,
)
_POSITION_DETAIL_COLUMNS = (TradingPosition.fills,)


# ---- 寫入 ----
def _with_account(account_id: uuid.UUID, rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    return [{"account_id": account_id, **row} for row in rows]


def replace_rows_since(
    session: Session,
    model: type[Any],
    account_id: uuid.UUID,
    time_column: Any,
    since: datetime | None,
    rows: Sequence[Mapping[str, Any]],
) -> None:
    """把這個帳戶在 `since` 之後（含）的列換成 `rows`；`since` 是 None 代表第一次寫入。"""
    if since is not None:
        session.execute(delete(model).where(model.account_id == account_id, time_column >= since))
    write_rows(session, model, _with_account(account_id, rows))


def upsert_by_setup(
    session: Session, model: type[Any], account_id: uuid.UUID, rows: Sequence[Mapping[str, Any]]
) -> None:
    """依（帳戶, Setup）寫入：還沒有就新增，已經有就整列更新（進場單與部位在了結之前會變）。"""
    for row in _with_account(account_id, rows):
        changed = {key: value for key, value in row.items() if key not in _KEY_COLUMNS}
        session.execute(
            pg_insert(model)
            .values(row)
            .on_conflict_do_update(index_elements=list(_KEY_COLUMNS), set_=changed)
        )


# ---- 策略 ----
def strategy_stmt(name: str) -> Select[tuple[TradingStrategy]]:
    return select(TradingStrategy).where(TradingStrategy.name == name).with_for_update()


def strategy_version_stmt(
    strategy_id: uuid.UUID, fingerprint: str
) -> Select[tuple[StrategyVersion]]:
    return select(StrategyVersion).where(
        StrategyVersion.strategy_id == strategy_id, StrategyVersion.fingerprint == fingerprint
    )


def latest_version_number_stmt(strategy_id: uuid.UUID) -> Select[tuple[int | None]]:
    return select(func.max(StrategyVersion.version)).where(
        StrategyVersion.strategy_id == strategy_id
    )


# ---- 帳戶 ----
def accounts_with_strategy_stmt(
    *, account_id: uuid.UUID | None = None, status: str | None = None, with_detail: bool = False
) -> Select[tuple[TradingAccount, StrategyVersion, TradingStrategy]]:
    """帳戶連同它的策略版本與策略，最新的在前。"""
    stmt = (
        select(TradingAccount, StrategyVersion, TradingStrategy)
        .join(StrategyVersion, StrategyVersion.id == TradingAccount.strategy_version_id)
        .join(TradingStrategy, TradingStrategy.id == StrategyVersion.strategy_id)
        .order_by(TradingAccount.created_at.desc(), TradingAccount.id.desc())
    )
    if account_id is not None:
        stmt = stmt.where(TradingAccount.id == account_id)
    if status is not None:
        stmt = stmt.where(TradingAccount.status == status)
    if with_detail:
        return stmt
    return stmt.options(
        *(defer(column) for column in _ACCOUNT_DETAIL_COLUMNS), defer(StrategyVersion.spec)
    )


def latest_account_id_stmt(*, active_only: bool = False) -> Select[tuple[uuid.UUID]]:
    """最近建立的帳戶（`active_only`：只看還在進行的）。"""
    stmt = select(TradingAccount.id).order_by(
        TradingAccount.created_at.desc(), TradingAccount.id.desc()
    )
    return stmt.where(TradingAccount.status.in_(ACTIVE_STATUSES)) if active_only else stmt


def active_account_named_stmt(name: str) -> Select[tuple[uuid.UUID]]:
    return select(TradingAccount.id).where(
        TradingAccount.name == name, TradingAccount.status.in_(ACTIVE_STATUSES)
    )


def active_account_ids_stmt() -> Select[tuple[uuid.UUID]]:
    """還在進行（執行中，或已要求停止、還沒處理）的帳戶，最久沒有處理的在前。

    一輪的時間不夠處理完所有帳戶時，沒輪到的下一輪排在最前面——不會每一輪都是同一個被擠掉。
    """
    return (
        select(TradingAccount.id)
        .where(TradingAccount.status.in_(ACTIVE_STATUSES))
        .order_by(
            TradingAccount.last_tick_at.asc().nulls_first(),
            TradingAccount.created_at,
            TradingAccount.id,
        )
    )


def active_account_count_stmt() -> Select[tuple[int]]:
    return (
        select(func.count())
        .select_from(TradingAccount)
        .where(TradingAccount.status.in_(ACTIVE_STATUSES))
    )


# ---- 帳本的查詢 ----
def stored_scores_stmt(account_id: uuid.UUID) -> Select[tuple[str, float | None]]:
    """這個帳戶已經記下來的每一個 Setup 與當時的模型分數。"""
    return select(TradingSignal.setup_id, TradingSignal.score).where(
        TradingSignal.account_id == account_id
    )


def signals_stmt(
    account_id: uuid.UUID, *, action: str | None = None
) -> Select[tuple[TradingSignal]]:
    """訊號，最新的在前。清單不讀每一筆的檢查明細、Setup 內容與特徵（單筆用 `signal_stmt`）。"""
    stmt = (
        select(TradingSignal)
        .where(TradingSignal.account_id == account_id)
        .order_by(TradingSignal.detected_at.desc(), TradingSignal.setup_id)
        .options(*(defer(column) for column in _SIGNAL_DETAIL_COLUMNS))
    )
    return stmt if action is None else stmt.where(TradingSignal.action == action)


def signal_count_stmt(account_id: uuid.UUID, *, action: str | None = None) -> Select[tuple[int]]:
    stmt = (
        select(func.count())
        .select_from(TradingSignal)
        .where(TradingSignal.account_id == account_id)
    )
    return stmt if action is None else stmt.where(TradingSignal.action == action)


def signal_stmt(account_id: uuid.UUID, setup_id: str) -> Select[tuple[TradingSignal]]:
    return select(TradingSignal).where(
        TradingSignal.account_id == account_id, TradingSignal.setup_id == setup_id
    )


def orders_stmt(
    account_id: uuid.UUID, *, order_status: str | None = None
) -> Select[tuple[TradingOrder]]:
    stmt = (
        select(TradingOrder)
        .where(TradingOrder.account_id == account_id)
        .order_by(TradingOrder.submitted_at.desc(), TradingOrder.setup_id)
    )
    return stmt if order_status is None else stmt.where(TradingOrder.status == order_status)


def order_count_stmt(
    account_id: uuid.UUID, *, order_status: str | None = None
) -> Select[tuple[int]]:
    stmt = (
        select(func.count()).select_from(TradingOrder).where(TradingOrder.account_id == account_id)
    )
    return stmt if order_status is None else stmt.where(TradingOrder.status == order_status)


def open_positions_stmt(account_id: uuid.UUID) -> Select[tuple[TradingPosition]]:
    """還持有的部位，先進場的在前。"""
    return (
        select(TradingPosition)
        .where(TradingPosition.account_id == account_id, TradingPosition.status == "open")
        .order_by(TradingPosition.entry_time, TradingPosition.setup_id)
    )


def closed_positions_stmt(account_id: uuid.UUID) -> Select[tuple[TradingPosition]]:
    """已經出場的交易，最後出場的在前。清單不讀成交明細（單筆用 `closed_position_stmt`）。"""
    return (
        select(TradingPosition)
        .where(TradingPosition.account_id == account_id, TradingPosition.status == "closed")
        .order_by(TradingPosition.sequence.desc())
        .options(*(defer(column) for column in _POSITION_DETAIL_COLUMNS))
    )


def closed_position_count_stmt(account_id: uuid.UUID) -> Select[tuple[int]]:
    return (
        select(func.count())
        .select_from(TradingPosition)
        .where(TradingPosition.account_id == account_id, TradingPosition.status == "closed")
    )


def closed_position_stmt(account_id: uuid.UUID, sequence: int) -> Select[tuple[TradingPosition]]:
    return select(TradingPosition).where(
        TradingPosition.account_id == account_id, TradingPosition.sequence == sequence
    )


def transactions_stmt(account_id: uuid.UUID) -> Select[tuple[TradingTransaction]]:
    """交易明細，最新的在前。"""
    return (
        select(TradingTransaction)
        .where(TradingTransaction.account_id == account_id)
        .order_by(TradingTransaction.sequence.desc())
    )


def transaction_count_stmt(account_id: uuid.UUID) -> Select[tuple[int]]:
    return (
        select(func.count())
        .select_from(TradingTransaction)
        .where(TradingTransaction.account_id == account_id)
    )


def equity_stmt(account_id: uuid.UUID) -> Select[tuple[datetime, float, float]]:
    return (
        select(TradingEquityPoint.time, TradingEquityPoint.balance, TradingEquityPoint.equity)
        .where(TradingEquityPoint.account_id == account_id)
        .order_by(TradingEquityPoint.time)
    )


# ---- 市場資料到哪裡了 ----
def last_closed_candle_close(
    session: Session, symbol_id: int, timeframe: Timeframe
) -> datetime | None:
    """最後一根已收盤 K 線的收盤時間；完全沒有時是 None。"""
    opened = latest_candle_open_time(session, symbol_id, timeframe, closed_only=True)
    return None if opened is None else opened + timeframe.delta


def recent_funding_times(session: Session, symbol_id: int, count: int) -> list[datetime]:
    """最近 `count` 次資金費率的結算時間，由舊到新。"""
    stmt = (
        select(FundingRateRecord.funding_time)
        .where(FundingRateRecord.symbol_id == symbol_id)
        .order_by(FundingRateRecord.funding_time.desc())
        .limit(count)
    )
    return sorted(session.scalars(stmt).all())
