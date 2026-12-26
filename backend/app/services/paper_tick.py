"""模擬交易的一次處理（在 worker 內以同步方式進行）。

排程每隔一段時間對每個進行中的帳戶做一次：

1. **更新行情**：把資料庫裡的 K 線與資金費率補到現在（只讀取公開的市場資料）。
2. **算出可以處理到哪一刻**：那一刻以前的 K 線與資金費率必須都已經在資料庫裡
   （見 `modules/paper_trading/horizon.py`）。還在形成中的 K 線永遠不會被用到。
3. **重算**：從帳戶開始的那一刻，用與回測相同的引擎（規則引擎 → 決策與風險 → 撮合）
   重新算到那一刻，結束時不平倉。
4. **確認歷史沒有變**：重算的結果裡，上一次已經記錄的部分必須一模一樣（同一個雜湊）。
   不一樣就把帳戶標記為 `failed`，已經記錄的內容保持原樣——不會默默改寫歷史。
5. **寫入**：只寫上一次之後才出現或有變動的列，連同帳戶此刻的餘額、權益、曝險與績效。
6. **停止**：使用者要求停止、到了期限，或帳戶權益歸零時，部位以最後一根的收盤價平倉、
   進場單取消，帳戶變成 `stopped`。

每次從頭重算，所以 worker 重啟、漏掉幾次排程都不影響結果：下一次處理會算到同樣的狀態。
模型的分數例外——它只在 Setup 第一次出現時算一次，之後沿用當時記下來的分數
（「當時的預測」不會因為重算而改變）。

同一個帳戶同時只有一個執行者（以帳戶 ID 為鍵的 advisory lock）。
"""

import logging
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from sqlalchemy.orm import Session

from app.core.jsonable import json_safe
from app.core.timeframes import ensure_utc
from app.database.locks import LockNotAcquiredError, advisory_lock, uuid_lock_key
from app.models import StrategyVersion, TradingAccount, TradingSymbol
from app.modules.backtesting.config import BacktestSpec
from app.modules.backtesting.metrics import compute_metrics
from app.modules.backtesting.signals import generate_signals
from app.modules.backtesting.simulator import (
    ModelFilter,
    SessionSimulation,
    SymbolMarket,
    simulate_session,
)
from app.modules.backtesting.types import Invalidation, Signal
from app.modules.market_data.errors import MarketDataError
from app.modules.market_data.provider import MarketDataProvider
from app.modules.paper_trading.account import account_snapshot
from app.modules.paper_trading.horizon import data_horizon
from app.modules.paper_trading.ledger import Ledger, build_ledger, session_named
from app.modules.paper_trading.strategy import session_spec
from app.modules.risk_management.contract import ContractSpec
from app.repositories.trading import stored_scores_stmt
from app.services.backtest_model_rules import ModelFilterError
from app.services.backtest_models import load_models, score_signals
from app.services.backtest_source import (
    BacktestSourceError,
    MarketSource,
    data_version,
    load_market_source,
    require_bar_budget,
    require_symbols,
    source_summary,
    source_warnings,
)
from app.services.paper_feed import feed_state, refresh_market_data
from app.services.paper_sessions import (
    ACTIVE,
    MAX_ERROR_MESSAGE_LENGTH,
    PaperAlreadyTickingError,
    PaperSessionError,
    PaperSessionNotFoundError,
    PaperStatus,
    StopReason,
)
from app.services.paper_store import store_ledger

logger = logging.getLogger(__name__)

INTERNAL_ERROR_MESSAGE = "內部錯誤，詳細內容請查看 worker 日誌"
DIVERGED_MESSAGE = (
    "重算的結果與已經記錄的歷史不一致（到 {as_of} 為止）：那段期間的市場資料在記錄之後"
    "被修改或補上了，或程式的行為改變了。帳戶已停止更新，已經記錄的內容保持原樣；"
    "要繼續請用同一份策略設定開始新的模擬交易"
)
ENDING_RETRY_LIMIT = 3
"""正在停止、或已經過了期限的帳戶連續失敗時，最多處理幾次（再多也只是佔著名額）。"""
GAVE_UP_MESSAGE = (
    "連續 {count} 次處理失敗，帳戶已停止更新；已經記錄的內容保持原樣。最後一次的錯誤：{error}"
)
ENDING_GAVE_UP_MESSAGE = (
    "結束時的平倉與取消沒有完成：連續 {count} 次處理失敗，帳戶已停止更新；已經記錄的內容保持原樣"
    "（還持有的部位與進場單停在最後一次記錄的樣子）。最後一次的錯誤：{error}"
)
# 這些例外的訊息可以直接告訴使用者；其他的只留類別名稱（細節在 worker 日誌裡）
_USER_ERRORS = (PaperSessionError, BacktestSourceError, ModelFilterError, MarketDataError)

ProviderFactory = Callable[[str], MarketDataProvider]


class TickOutcome(StrEnum):
    SKIPPED = "skipped"
    """帳戶已經結束，沒有做任何事。"""
    WAITING = "waiting"
    """沒有新的 K 線可以處理。"""
    ADVANCED = "advanced"
    STOPPED = "stopped"
    FAILED = "failed"
    """帳戶不能再繼續（歷史不一致、設定無法使用），已標記為 failed。"""
    ERROR = "error"
    """這一次沒有成功（暫時的問題）；帳戶還在進行，下一次再試。"""


@dataclass(frozen=True, slots=True)
class TickSettings:
    max_bars: int
    """一次重算最多讀取幾根 K 線。"""
    feed_max_pages: int
    """更新行情時，每個序列一次最多補幾段。"""
    max_consecutive_failures: int
    """連續幾次處理失敗就把帳戶標記為 failed。"""


@dataclass(frozen=True, slots=True)
class TickResult:
    account_id: uuid.UUID
    outcome: TickOutcome
    as_of: datetime | None = None
    detail: str | None = None


class _FatalError(Exception):
    """帳戶不能再繼續。訊息可以直接告訴使用者。"""


def _reworded(messages: Sequence[str]) -> list[str]:
    """資料與績效的提醒沿用回測的那一套，只把「回測」換成「模擬交易」。"""
    return [message.replace("回測", "模擬交易") for message in messages]


def _paper_worded(value: Any) -> Any:
    """績效裡的每一段文字（提醒、算不出某個指標的原因）也一樣：把「回測」換成「模擬交易」。"""
    if isinstance(value, str):
        return value.replace("回測", "模擬交易")
    if isinstance(value, Mapping):
        return {key: _paper_worded(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_paper_worded(item) for item in value]
    return value


def _public_message(exc: Exception) -> str:
    if isinstance(exc, _USER_ERRORS):
        # 訊息可能帶著資料來源回應的原文：換行與控制字元一律收成空白，不讓它影響畫面或日誌的排版
        return " ".join(str(exc).split())[:MAX_ERROR_MESSAGE_LENGTH]
    return f"{type(exc).__name__}：{INTERNAL_ERROR_MESSAGE}"


# ---- 重算 ----
@dataclass(frozen=True, slots=True, eq=False)
class _Replay:
    """一次重算的輸入（讀好的資料、偵測到的 Setup、模型分數），可以算出帳本。"""

    spec: BacktestSpec
    sources: Sequence[MarketSource]
    markets: Mapping[str, SymbolMarket]
    contracts: Mapping[str, ContractSpec]
    signals: Sequence[Signal]
    invalidations: Sequence[Invalidation]
    model_filter: ModelFilter | None
    bars_processed: Mapping[str, Mapping[str, int]]
    notes: Sequence[str]
    """模型適用範圍與分數的提醒。"""

    def run(self, *, is_final: bool = False) -> tuple[SessionSimulation, Ledger]:
        simulation = simulate_session(
            self.spec,
            self.markets,
            self.signals,
            self.invalidations,
            model_filter=self.model_filter,
            is_final=is_final,
        )
        return simulation, build_ledger(simulation, self.spec, self.contracts)


def _model_filter(
    session: Session, account: TradingAccount, spec: BacktestSpec, signals: Sequence[Signal]
) -> tuple[ModelFilter | None, list[str]]:
    """策略有模型時，每一個 Setup 的分數：已經記錄過的沿用當時的分數，新出現的才計算。"""
    models = load_models(session, spec)
    if not models:
        return None, []
    model = models[0]
    recorded = {
        setup_id: score for setup_id, score in session.execute(stored_scores_stmt(account.id))
    }
    fresh = [signal for signal in signals if signal.setup.setup_id not in recorded]
    scored, notes = score_signals(model, fresh)
    scores = {**scored.scores, **recorded}
    return ModelFilter(scored.name, scored.threshold, scores), [*model.warnings, *notes]


def _replay(
    session: Session,
    account: TradingAccount,
    spec: BacktestSpec,
    symbols: Sequence[TradingSymbol],
    max_bars: int,
) -> _Replay:
    require_bar_budget(session, spec, symbols, max_bars)
    sources = [
        load_market_source(session, spec, symbol, requires_bars_in_range=False)
        for symbol in symbols
    ]
    engine_timeframes = {*spec.engine_timeframes, spec.regime.timeframe}
    detected = [
        generate_signals(
            source.symbol,
            {
                timeframe: bars
                for timeframe, bars in source.data.series.items()
                if timeframe in engine_timeframes
            },
            spec=spec,
            funding=source.data.funding,
            includes_end=True,
        )
        for source in sources
    ]
    signals = [signal for item in detected for signal in item.signals]
    model_filter, notes = _model_filter(session, account, spec, signals)
    return _Replay(
        spec=spec,
        sources=sources,
        markets={source.symbol: source.market(spec) for source in sources},
        contracts={source.symbol: source.contract for source in sources},
        signals=signals,
        invalidations=[event for item in detected for event in item.invalidations],
        model_filter=model_filter,
        bars_processed={
            item.symbol: {
                timeframe.value: count for timeframe, count in item.bars_processed.items()
            }
            for item in detected
        },
        notes=notes,
    )


# ---- 寫入 ----
def _record(
    session: Session,
    account: TradingAccount,
    replay: _Replay,
    simulation: SessionSimulation,
    ledger: Ledger,
    *,
    since: datetime | None,
    moment: datetime,
) -> None:
    """把帳本裡從 `since` 起有變動的列寫進去，並更新帳戶此刻的樣子。"""
    spec = replay.spec
    store_ledger(session, account.id, ledger, since=since)
    # 還持有部位時，期末權益、淨損益與報酬率要含未實現損益（與帳戶的權益一致）
    metrics = compute_metrics(
        simulation.result,
        initial_equity=spec.account.initial_equity,
        start=spec.start,
        end=spec.end,
        final_equity=simulation.equity,
    )
    summary = source_summary(spec, replay.sources)
    summary["bars_processed"] = dict(replay.bars_processed)
    summary["data_version"] = data_version(replay.sources)
    account.as_of = ledger.as_of
    account.balance = simulation.balance
    account.equity = simulation.equity
    account.snapshot = json_safe(account_snapshot(simulation, spec))
    account.performance = _paper_worded(
        json_safe({**metrics, "orders": session_named(metrics["orders"])})
    )
    account.history_checksum = ledger.checksum()
    account.source_data = summary
    account.warnings = _reworded([*source_warnings(spec, replay.sources), *replay.notes])
    account.last_advanced_at = moment


def _finish(account: TradingAccount, reason: StopReason, moment: datetime) -> None:
    account.status = PaperStatus.STOPPED.value
    account.stop_reason = reason.value
    account.stopped_at = moment
    account.waiting_for = None


def _stop_reason(
    account: TradingAccount, simulation: SessionSimulation, limit: datetime
) -> StopReason | None:
    if simulation.result.depleted_at is not None:
        return StopReason.DEPLETED
    if account.status == PaperStatus.STOPPING.value:
        return StopReason.REQUESTED
    if simulation.as_of >= limit:
        return StopReason.EXPIRED
    return None


# ---- 一次處理 ----
def _restore_spec(session: Session, account: TradingAccount) -> BacktestSpec:
    """帳戶的策略設定（時間範圍先放帳戶的起訖，實際的結束時刻每次重算時再換）。"""
    version = session.get(StrategyVersion, account.strategy_version_id)
    if version is None:
        raise _FatalError("這個帳戶的策略版本已經不存在，無法繼續")
    try:
        return session_spec(version.spec, start=account.started_at, end=account.expires_at)
    except ValueError as exc:
        raise _FatalError(f"這個帳戶儲存的策略設定無法使用：{exc}") from exc


def _refresh(
    session: Session,
    provider_for: ProviderFactory,
    spec: BacktestSpec,
    symbols: Sequence[TradingSymbol],
    settings: TickSettings,
    moment: datetime,
) -> str | None:
    """更新行情；資料來源有問題時回傳訊息（這一次就用資料庫裡已經有的資料）。"""
    try:
        refresh_market_data(
            session,
            provider_for(spec.exchange),
            symbols,
            spec.data_timeframes,
            now=moment,
            max_pages=settings.feed_max_pages,
        )
    except MarketDataError as exc:
        session.rollback()  # 捨棄沒寫完的那一段；已經 commit 的保留
        logger.warning("模擬交易更新行情失敗：%s", exc)
        return f"更新行情失敗：{_public_message(exc)}"
    return None


def _target(
    account: TradingAccount, horizon_as_of: datetime | None, limit: datetime
) -> datetime | None:
    """這一次要處理到的時刻：資料完整到哪裡就到哪裡，不超過期限，也不會往回走。"""
    target = None if horizon_as_of is None else min(horizon_as_of, limit)
    if account.as_of is None:
        return target
    return account.as_of if target is None else max(target, account.as_of)


def _process(
    session: Session,
    account: TradingAccount,
    provider_for: ProviderFactory,
    settings: TickSettings,
    moment: datetime,
) -> TickOutcome:
    base = _restore_spec(session, account)
    execution = base.execution.timeframe
    symbols = require_symbols(session, base)
    feed_problem = _refresh(session, provider_for, base, symbols, settings, moment)
    horizon = data_horizon(
        feed_state(session, symbols, base.data_timeframes), execution, now=moment
    )
    limit = execution.floor(account.expires_at)
    target = _target(account, horizon.as_of, limit)
    is_stopping = account.status == PaperStatus.STOPPING.value

    account.ticks += 1
    account.last_tick_at = moment
    account.waiting_for = horizon.waiting_for
    account.error_message = feed_problem
    # 走到這裡代表這一次的處理沒有出錯。行情來源暫時連不上不算失敗：帳戶用已經有的資料繼續
    account.consecutive_failures = 0

    if target is None or target <= account.started_at:
        # 帳戶開始之後還沒有任何一根撮合 K 線收盤：沒有東西可以算
        if is_stopping:
            _finish(account, StopReason.REQUESTED, moment)
            return TickOutcome.STOPPED
        return TickOutcome.WAITING
    if account.as_of is not None and target <= account.as_of and not is_stopping:
        return TickOutcome.WAITING

    replay = _replay(session, account, replace(base, end=target), symbols, settings.max_bars)
    simulation, ledger = replay.run()
    previous = account.as_of
    if previous is not None and ledger.checksum(until=previous) != account.history_checksum:
        raise _FatalError(DIVERGED_MESSAGE.format(as_of=previous.isoformat()))
    _record(session, account, replay, simulation, ledger, since=previous, moment=moment)

    reason = _stop_reason(account, simulation, limit)
    if reason is None:
        return TickOutcome.ADVANCED
    if reason is not StopReason.DEPLETED:
        # 同樣的輸入再算一次，這次在最後一刻把部位平倉、進場單取消
        closed, final = replay.run(is_final=True)
        _record(session, account, replay, closed, final, since=target, moment=moment)
    _finish(account, reason, moment)
    return TickOutcome.STOPPED


def _reload(session: Session, account_id: uuid.UUID) -> TradingAccount | None:
    """捨棄這一次還沒 commit 的內容，把帳戶讀回來（連線壞掉時換一條）。"""
    try:
        session.rollback()
    except Exception:
        logger.warning("模擬交易 %s 的連線無法 rollback，改為丟棄連線", account_id)
        session.invalidate()
    return session.get(TradingAccount, account_id)


def _mark_failed(account: TradingAccount, message: str, moment: datetime) -> None:
    account.status = PaperStatus.FAILED.value
    account.error_message = message[:MAX_ERROR_MESSAGE_LENGTH]
    account.stopped_at = moment
    account.waiting_for = None


def _gave_up_message(
    account: TradingAccount, settings: TickSettings, moment: datetime, error: str
) -> str | None:
    """連續失敗的次數到了上限時，要寫進帳戶的訊息；還沒到是 None。

    一直失敗的帳戶不會自己結束（停止與到期都要先重算成功），留著只會佔住名額、名稱與
    worker 的時間。正在停止或已經過了期限的帳戶本來就該結束了，只再試幾次。
    """
    is_ending = account.status == PaperStatus.STOPPING.value or moment >= account.expires_at
    limit = settings.max_consecutive_failures
    if is_ending:
        limit = min(limit, ENDING_RETRY_LIMIT)
    if account.consecutive_failures < limit:
        return None
    template = ENDING_GAVE_UP_MESSAGE if is_ending else GAVE_UP_MESSAGE
    return template.format(count=account.consecutive_failures, error=error)


def _tick_locked(
    session: Session,
    account: TradingAccount,
    provider_for: ProviderFactory,
    settings: TickSettings,
    moment: datetime,
) -> TickResult:
    account_id = account.id
    try:
        outcome = _process(session, account, provider_for, settings, moment)
        session.commit()
        return TickResult(account_id, outcome, account.as_of, account.waiting_for)
    except _FatalError as exc:
        logger.error("模擬交易 %s 無法繼續：%s", account_id, exc)
        failed = _reload(session, account_id)
        if failed is None:
            return TickResult(account_id, TickOutcome.FAILED, detail=str(exc))
        _mark_failed(failed, str(exc), moment)
        outcome = TickOutcome.FAILED
    except Exception as exc:
        if isinstance(exc, _USER_ERRORS):
            logger.warning("模擬交易 %s 這一次沒有成功：%s", account_id, exc)
        else:
            logger.error("模擬交易 %s 這一次沒有成功（非預期的錯誤）", account_id, exc_info=exc)
        failed = _reload(session, account_id)
        if failed is None:
            return TickResult(account_id, TickOutcome.ERROR, detail=_public_message(exc))
        failed.error_message = _public_message(exc)
        failed.consecutive_failures += 1
        outcome = TickOutcome.ERROR
        gave_up = _gave_up_message(failed, settings, moment, failed.error_message)
        if gave_up is not None:
            logger.error("模擬交易 %s 連續失敗太多次，標記為 failed", account_id)
            _mark_failed(failed, gave_up, moment)
            outcome = TickOutcome.FAILED
    failed.ticks += 1
    failed.last_tick_at = moment
    session.commit()
    return TickResult(account_id, outcome, failed.as_of, failed.error_message)


def tick_account(
    session: Session,
    account_id: uuid.UUID,
    *,
    provider_for: ProviderFactory,
    settings: TickSettings,
    now: datetime | None = None,
) -> TickResult:
    """對一個帳戶做一次處理。已經結束的帳戶不做任何事。

    暫時的問題（資料來源連不上、資料不足）不會丟出例外：寫進帳戶的 `error_message`，
    回傳 `ERROR`，下一次再試；連續失敗太多次（`settings.max_consecutive_failures`）就標記為
    `failed`。帳戶正由另一個執行者處理時丟出 `PaperAlreadyTickingError`。
    `now`：這一次處理的基準時刻（測試可以注入）；決定哪些 K 線算已經收盤。
    """
    account = session.get(TradingAccount, account_id)
    if account is None:
        raise PaperSessionNotFoundError(f"找不到模擬交易 {account_id}")
    moment = ensure_utc(now) if now else datetime.now(UTC)
    try:
        with advisory_lock(session, uuid_lock_key(account_id)):
            session.refresh(account)  # 取得鎖之後再確認一次狀態
            if account.status not in ACTIVE:
                return TickResult(account_id, TickOutcome.SKIPPED, account.as_of)
            return _tick_locked(session, account, provider_for, settings, moment)
    except LockNotAcquiredError as exc:
        raise PaperAlreadyTickingError(f"模擬交易 {account_id} 正在處理中") from exc


def summarize(result: TickResult) -> dict[str, Any]:
    """一次處理的結果（給 Celery 的工作結果與日誌用）。"""
    return {
        "account_id": str(result.account_id),
        "outcome": result.outcome.value,
        "as_of": result.as_of.isoformat() if result.as_of else None,
        "detail": result.detail,
    }
