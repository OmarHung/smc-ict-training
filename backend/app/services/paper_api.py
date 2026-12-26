"""Paper Trading API 的應用層流程（async）。只做查詢、建立與要求停止，不在 API 行程內處理帳戶。

帳戶的處理（更新行情、重算、寫入）在 worker 內進行，由排程每隔一段時間觸發；這裡在開始與
停止之後會額外派送一次，讓使用者不必等到下一輪排程——派送失敗不影響結果，只是晚一點。
"""

import asyncio
import logging
import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import status
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AppError, NotFoundError
from app.models import (
    ModelRecord,
    StrategyVersion,
    TradingAccount,
    TradingPosition,
    TradingSignal,
    TradingStrategy,
)
from app.modules.backtesting.config import MIN_TRADES_FOR_STATISTICS, BacktestSpec
from app.modules.backtesting.curve import equity_curve
from app.modules.backtesting.types import EquityPoint
from app.modules.paper_trading.strategy import MAX_PAPER_AI_FILTERS, parse_strategy
from app.repositories.trading import (
    accounts_with_strategy_stmt,
    active_account_count_stmt,
    active_account_named_stmt,
    closed_position_count_stmt,
    closed_position_stmt,
    closed_positions_stmt,
    equity_stmt,
    latest_account_id_stmt,
    open_positions_stmt,
    order_count_stmt,
    orders_stmt,
    signal_count_stmt,
    signal_stmt,
    signals_stmt,
    transaction_count_stmt,
    transactions_stmt,
)
from app.schemas.backtest import EquityPointOut
from app.schemas.paper_trading import (
    PaperModelOut,
    PaperOptionsOut,
    PaperOrderOut,
    PaperPerformanceOut,
    PaperPositionOut,
    PaperSessionDetailOut,
    PaperSessionOut,
    PaperSignalDetailOut,
    PaperSignalOut,
    PaperStartRequest,
    PaperStrategyOut,
    PaperTradeDetailOut,
    PaperTradeOut,
    PaperTransactionOut,
)
from app.services.audit import record_audit
from app.services.backtest_api import backtest_options, require_models, require_symbols
from app.services.job_dispatch import JobDispatcher
from app.services.paper_sessions import (
    TICK_TASK,
    PaperStatus,
    bar_budget_problem,
    create_account,
    market_problem,
    paper_cost_problem,
)

logger = logging.getLogger(__name__)

START_AUDIT_ACTION = "paper.session.start"
STOP_AUDIT_ACTION = "paper.session.stop"
# 「開始模擬交易」共用的一把 advisory lock（任意選定的常數；帳戶的鎖是由 UUID 換算的 64 位元整數）
START_LOCK_KEY = 7_077_000_001
UNPROCESSABLE = status.HTTP_422_UNPROCESSABLE_CONTENT
CONFLICT = status.HTTP_409_CONFLICT
PERCENT = 100.0


def current_time() -> datetime:
    """現在的時間（測試可以替換）。"""
    return datetime.now(UTC)


# ---- 輸出 ----
def _strategy_out(version: StrategyVersion, strategy: TradingStrategy) -> PaperStrategyOut:
    return PaperStrategyOut(
        name=strategy.name,
        version=version.version,
        version_id=version.id,
        fingerprint=version.fingerprint,
        rule_version=version.rule_version,
        setup_version=version.setup_version,
        feature_version=version.feature_version,
        engine_version=version.engine_version,
        model_id=version.model_id,
        threshold=version.threshold,
    )


def _session_fields(
    account: TradingAccount, version: StrategyVersion, strategy: TradingStrategy
) -> dict[str, Any]:
    return {
        "id": account.id,
        "name": account.name,
        "mode": account.mode,
        "status": account.status,
        "stop_reason": account.stop_reason,
        "exchange": account.exchange,
        "symbols": list(account.symbols),
        "execution_timeframe": account.execution_timeframe,
        "strategy": _strategy_out(version, strategy),
        "initial_equity": account.initial_equity,
        "balance": account.balance,
        "equity": account.equity,
        "total_return_pct": (account.equity / account.initial_equity - 1.0) * PERCENT,
        "started_at": account.started_at,
        "expires_at": account.expires_at,
        "as_of": account.as_of,
        "waiting_for": account.waiting_for,
        "ticks": account.ticks,
        "last_tick_at": account.last_tick_at,
        "last_advanced_at": account.last_advanced_at,
        "consecutive_failures": account.consecutive_failures,
        "error_message": account.error_message,
        "requested_by": account.requested_by,
        "stop_requested_by": account.stop_requested_by,
        "stop_requested_at": account.stop_requested_at,
        "created_at": account.created_at,
        "stopped_at": account.stopped_at,
    }


async def _session_out(db: AsyncSession, account_id: uuid.UUID) -> PaperSessionOut:
    row = (await db.execute(accounts_with_strategy_stmt(account_id=account_id))).one_or_none()
    if row is None:
        raise NotFoundError(f"找不到模擬交易 {account_id}")
    return PaperSessionOut(**_session_fields(*row))


async def _resolve(db: AsyncSession, session_id: uuid.UUID | None) -> uuid.UUID:
    """要查詢的是哪一個帳戶：沒有指定時是最近建立的那一個。"""
    if session_id is None:
        latest = await db.scalar(latest_account_id_stmt().limit(1))
        if latest is None:
            raise NotFoundError("還沒有任何模擬交易")
        return latest
    found = await db.scalar(select(TradingAccount.id).where(TradingAccount.id == session_id))
    if found is None:
        raise NotFoundError(f"找不到模擬交易 {session_id}")
    return session_id


# ---- 開始 ----
def _parse_strategy(request: PaperStartRequest) -> BacktestSpec:
    try:
        spec = parse_strategy(request.spec)
    except ValueError as exc:
        raise AppError("VALIDATION_ERROR", str(exc), status_code=UNPROCESSABLE) from exc
    problem = paper_cost_problem(spec)
    if problem:
        raise AppError("VALIDATION_ERROR", problem, status_code=UNPROCESSABLE)
    return spec


def _session_days(requested: int | None, settings: Settings) -> int:
    if requested is None:
        return settings.paper_default_session_days
    if requested > settings.paper_max_session_days:
        raise AppError(
            "VALIDATION_ERROR",
            f"max_days 最多 {settings.paper_max_session_days} 天（收到 {requested}）",
            status_code=UNPROCESSABLE,
        )
    return requested


async def _serialize_starts(db: AsyncSession) -> None:
    """同時送出的開始請求一個一個來，直到這個交易結束（commit 或 rollback 時鎖自動釋放）。

    名額與名稱的檢查都是「先查、再寫」：不排隊的話，兩個請求可能各自通過檢查，
    超過名額或出現兩個同名的帳戶。
    """
    await db.execute(select(func.pg_advisory_xact_lock(START_LOCK_KEY)))


async def _require_capacity(db: AsyncSession, max_running: int) -> None:
    """進行中的模擬交易太多時不再收新的：每個帳戶每次處理都要從頭重算。"""
    running = await db.scalar(active_account_count_stmt()) or 0
    if running >= max_running:
        raise AppError(
            "TOO_MANY_PAPER_SESSIONS",
            f"進行中的模擬交易已經有 {running} 個（上限 {max_running} 個）："
            "請先停止其中一個再開始新的",
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        )


async def _require_unused_name(db: AsyncSession, name: str) -> None:
    if await db.scalar(active_account_named_stmt(name).limit(1)) is not None:
        raise AppError(
            "PAPER_SESSION_ALREADY_RUNNING",
            f"名稱是 {name} 的模擬交易還在進行中：請先停止它，或換一個名稱",
            status_code=CONFLICT,
        )


async def _dispatch_tick(dispatch: JobDispatcher, account_id: uuid.UUID) -> bool:
    """請 worker 馬上處理這個帳戶一次。失敗時只記錄：排程下一輪會處理到它。"""
    try:
        await asyncio.to_thread(dispatch, TICK_TASK, str(account_id))
    except Exception as exc:
        # 例外訊息可能含有佇列的連線字串，只記錄類別名稱
        logger.error("無法派送模擬交易 %s 的處理工作：%s", account_id, type(exc).__name__)
        return False
    return True


async def start_session(
    db: AsyncSession,
    request: PaperStartRequest,
    *,
    actor: str,
    request_ip: str | None,
    dispatch: JobDispatcher,
    settings: Settings,
) -> tuple[PaperSessionOut, bool]:
    """驗證 → 建立帳戶並寫入稽核紀錄（同一個交易）→ 請 worker 處理第一次。

    回傳（帳戶, 有沒有派送成功）。
    """
    strategy = _parse_strategy(request)
    max_days = _session_days(request.max_days, settings)
    now = current_time()
    started_at = strategy.execution.timeframe.ceil(now)
    spec = replace(strategy, start=started_at, end=started_at + timedelta(days=max_days))
    too_many_bars = bar_budget_problem(spec, max_bars=settings.backtest_max_bars)
    if too_many_bars:
        raise AppError("VALIDATION_ERROR", too_many_bars, status_code=UNPROCESSABLE)
    await require_symbols(db, spec)
    await require_models(db, spec)
    await _serialize_starts(db)
    await _require_capacity(db, settings.paper_max_running_sessions)
    await _require_unused_name(db, request.name)
    problem = await db.run_sync(lambda session: market_problem(session, spec))
    if problem:
        raise AppError("MARKET_DATA_NOT_READY", problem, status_code=CONFLICT)
    try:
        account = await db.run_sync(
            lambda session: create_account(
                session,
                name=request.name,
                spec=spec,
                now=now,
                max_days=max_days,
                requested_by=actor,
            )
        )
    except ValueError as exc:
        raise AppError("VALIDATION_ERROR", str(exc), status_code=UNPROCESSABLE) from exc
    session_out = await _session_out(db, account.id)
    record_audit(
        db,
        actor=actor,
        action=START_AUDIT_ACTION,
        target_type="trading_account",
        target_id=str(account.id),
        request_ip=request_ip,
        detail={
            "name": account.name,
            "exchange": account.exchange,
            "symbols": list(account.symbols),
            "definitions": [definition.name for definition in spec.definitions],
            "ai_models": [item.model_id for item in spec.ai_filters],
            "max_days": max_days,
            "started_at": account.started_at.isoformat(),
            "expires_at": account.expires_at.isoformat(),
            "strategy_fingerprint": session_out.strategy.fingerprint,
            "strategy_version": session_out.strategy.version,
        },
    )
    await db.commit()  # worker 必須看得到帳戶才能處理
    return session_out, await _dispatch_tick(dispatch, account.id)


# ---- 停止 ----
async def _only_active(db: AsyncSession) -> uuid.UUID:
    active = (await db.scalars(latest_account_id_stmt(active_only=True).limit(2))).all()
    if not active:
        raise NotFoundError("目前沒有進行中的模擬交易")
    if len(active) > 1:
        raise AppError(
            "PAPER_SESSION_AMBIGUOUS",
            "進行中的模擬交易不只一個：請用 session_id 指定要停止哪一個",
            status_code=CONFLICT,
        )
    return active[0]


async def stop_session(
    db: AsyncSession,
    session_id: uuid.UUID | None,
    *,
    actor: str,
    request_ip: str | None,
    dispatch: JobDispatcher,
) -> tuple[PaperSessionOut, bool]:
    """要求停止。實際的平倉與取消進場單由 worker 在下一次處理時進行。

    已經要求過停止的再要求一次不會改變任何事；已經結束的回 409。
    """
    account_id = session_id or await _only_active(db)
    # 以資料庫當下的狀態為準：worker 可能正好在這時把帳戶標成已結束
    changed = await db.execute(
        update(TradingAccount)
        .where(TradingAccount.id == account_id, TradingAccount.status == PaperStatus.RUNNING.value)
        .values(
            status=PaperStatus.STOPPING.value,
            stop_requested_by=actor,
            stop_requested_at=current_time(),
        )
        .execution_options(synchronize_session=False)
    )
    if changed.rowcount == 1:  # type: ignore[attr-defined]
        record_audit(
            db,
            actor=actor,
            action=STOP_AUDIT_ACTION,
            target_type="trading_account",
            target_id=str(account_id),
            request_ip=request_ip,
        )
        await db.commit()
    else:
        current = await db.scalar(
            select(TradingAccount.status).where(TradingAccount.id == account_id)
        )
        if current is None:
            raise NotFoundError(f"找不到模擬交易 {account_id}")
        if current != PaperStatus.STOPPING.value:
            raise AppError(
                "PAPER_SESSION_NOT_ACTIVE",
                f"這個模擬交易已經結束（狀態是 {current}），不需要停止",
                status_code=CONFLICT,
            )
    session_out = await _session_out(db, account_id)
    return session_out, await _dispatch_tick(dispatch, account_id)


# ---- 帳戶 ----
async def list_sessions(
    db: AsyncSession, *, session_status: PaperStatus | None, limit: int
) -> list[PaperSessionOut]:
    stmt = accounts_with_strategy_stmt(status=session_status.value if session_status else None)
    rows = (await db.execute(stmt.limit(limit))).all()
    return [PaperSessionOut(**_session_fields(*row)) for row in rows]


async def _model_out(db: AsyncSession, model_id: uuid.UUID | None) -> PaperModelOut | None:
    model = await db.get(ModelRecord, model_id) if model_id else None
    if model is None:
        return None
    return PaperModelOut(
        id=model.id,
        name=model.name,
        version=model.version,
        task=model.task,
        algorithm=model.algorithm,
        passed_gates=bool((model.gates or {}).get("passed")),
    )


async def get_session(db: AsyncSession, session_id: uuid.UUID) -> PaperSessionDetailOut:
    stmt = accounts_with_strategy_stmt(account_id=session_id, with_detail=True)
    row = (await db.execute(stmt)).one_or_none()
    if row is None:
        raise NotFoundError(f"找不到模擬交易 {session_id}")
    account, version, strategy = row
    return PaperSessionDetailOut(
        **_session_fields(account, version, strategy),
        spec=version.spec,
        model=await _model_out(db, version.model_id),
        snapshot=account.snapshot,
        performance=account.performance,
        source_data=account.source_data,
        warnings=list(account.warnings or []),
        history_checksum=account.history_checksum,
    )


async def get_performance(db: AsyncSession, session_id: uuid.UUID | None) -> PaperPerformanceOut:
    account_id = await _resolve(db, session_id)
    row = (
        await db.execute(
            select(
                TradingAccount.status,
                TradingAccount.as_of,
                TradingAccount.snapshot,
                TradingAccount.performance,
                TradingAccount.warnings,
            ).where(TradingAccount.id == account_id)
        )
    ).one()
    trades = (row.performance or {}).get("trades") or 0
    return PaperPerformanceOut(
        session_id=account_id,
        status=row.status,
        as_of=row.as_of,
        costs_included=True,
        is_small_sample=trades < MIN_TRADES_FOR_STATISTICS,
        snapshot=row.snapshot,
        metrics=row.performance,
        warnings=list(row.warnings or []),
    )


# ---- 帳本 ----
async def list_positions(db: AsyncSession, session_id: uuid.UUID | None) -> list[PaperPositionOut]:
    account_id = await _resolve(db, session_id)
    rows = await db.scalars(open_positions_stmt(account_id))
    return [PaperPositionOut.model_validate(row) for row in rows]


async def list_trades(
    db: AsyncSession, session_id: uuid.UUID | None, *, limit: int, offset: int
) -> tuple[list[PaperTradeOut], int]:
    account_id = await _resolve(db, session_id)
    total = await db.scalar(closed_position_count_stmt(account_id)) or 0
    rows = await db.scalars(closed_positions_stmt(account_id).limit(limit).offset(offset))
    return [PaperTradeOut.model_validate(row) for row in rows], total


async def get_trade(
    db: AsyncSession, session_id: uuid.UUID | None, sequence: int
) -> PaperTradeDetailOut:
    account_id = await _resolve(db, session_id)
    trade: TradingPosition | None = await db.scalar(closed_position_stmt(account_id, sequence))
    if trade is None:
        raise NotFoundError(f"這個模擬交易沒有第 {sequence} 筆交易")
    signal: TradingSignal | None = await db.scalar(signal_stmt(account_id, trade.setup_id))
    return PaperTradeDetailOut(
        **PaperTradeOut.model_validate(trade).model_dump(),
        fills=trade.fills,
        signal=PaperSignalDetailOut.model_validate(signal) if signal else None,
    )


async def list_signals(
    db: AsyncSession, session_id: uuid.UUID | None, *, action: str | None, limit: int, offset: int
) -> tuple[list[PaperSignalOut], int]:
    account_id = await _resolve(db, session_id)
    total = await db.scalar(signal_count_stmt(account_id, action=action)) or 0
    rows = await db.scalars(signals_stmt(account_id, action=action).limit(limit).offset(offset))
    return [PaperSignalOut.model_validate(row) for row in rows], total


async def get_signal(
    db: AsyncSession, session_id: uuid.UUID | None, setup_id: str
) -> PaperSignalDetailOut:
    account_id = await _resolve(db, session_id)
    signal = await db.scalar(signal_stmt(account_id, setup_id))
    if signal is None:
        raise NotFoundError(f"這個模擬交易沒有 Setup {setup_id} 的訊號")
    return PaperSignalDetailOut.model_validate(signal)


async def list_orders(
    db: AsyncSession,
    session_id: uuid.UUID | None,
    *,
    order_status: str | None,
    limit: int,
    offset: int,
) -> tuple[list[PaperOrderOut], int]:
    account_id = await _resolve(db, session_id)
    total = await db.scalar(order_count_stmt(account_id, order_status=order_status)) or 0
    stmt = orders_stmt(account_id, order_status=order_status).limit(limit).offset(offset)
    return [PaperOrderOut.model_validate(row) for row in await db.scalars(stmt)], total


async def list_transactions(
    db: AsyncSession, session_id: uuid.UUID | None, *, limit: int, offset: int
) -> tuple[list[PaperTransactionOut], int]:
    account_id = await _resolve(db, session_id)
    total = await db.scalar(transaction_count_stmt(account_id)) or 0
    rows = await db.scalars(transactions_stmt(account_id).limit(limit).offset(offset))
    return [PaperTransactionOut.model_validate(row) for row in rows], total


async def get_equity(db: AsyncSession, session_id: uuid.UUID | None) -> list[EquityPointOut]:
    """權益曲線，壓成最多約 2,000 個點；第一個點是開始時的資金。"""
    account_id = await _resolve(db, session_id)
    initial, started_at = (
        await db.execute(
            select(TradingAccount.initial_equity, TradingAccount.started_at).where(
                TradingAccount.id == account_id
            )
        )
    ).one()
    points = [EquityPoint(*row) for row in await db.execute(equity_stmt(account_id))]
    return [
        EquityPointOut(
            time=point.time,
            balance=point.balance,
            equity=point.equity,
            equity_low=point.equity_low,
            drawdown_pct=point.drawdown_pct,
        )
        for point in equity_curve(points, initial, started_at)
    ]


# ---- 選項 ----
def paper_options(settings: Settings) -> PaperOptionsOut:
    return PaperOptionsOut(
        strategy=backtest_options(),
        limits={
            "max_running_sessions": settings.paper_max_running_sessions,
            "default_session_days": settings.paper_default_session_days,
            "max_session_days": settings.paper_max_session_days,
            "max_ai_filters": MAX_PAPER_AI_FILTERS,
        },
        tick_interval_seconds=settings.paper_tick_interval_seconds,
        live_trading_enabled=False,
    )
