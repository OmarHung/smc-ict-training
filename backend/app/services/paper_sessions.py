"""模擬交易帳戶：狀態、建立，以及它的各種錯誤。

API 與 worker 都會用到這個模組，所以這裡不載入任何模型或數值運算用的重量級套件。

帳戶的狀態：

- `running`：排程每隔一段時間處理一次（更新行情 → 重算 → 寫入新的紀錄）。
- `stopping`：使用者要求停止；下一次處理時把部位平倉、進場單取消，然後變成 `stopped`。
- `stopped`：已經結束。原因是 `requested`（使用者停止）、`expired`（到了設定的期限）
  或 `depleted`（帳戶權益歸零）。
- `failed`：不能再繼續——重算的結果與已經記錄的歷史不一致、設定已經無法使用，
  或連續處理失敗太多次。已經記錄的內容保持原樣，不會被改寫。

暫時的問題不會改變狀態，帳戶留在 `running`，下一次處理時再試：

- 行情來源連不上、行情還沒到：`error_message` / `waiting_for` 說明情況，帳戶用已經有的資料繼續。
- 重算或寫入出錯：`error_message` 記下原因，`consecutive_failures` 加一；連續到達上限
  （`PAPER_MAX_CONSECUTIVE_FAILURES`；正在停止或已經過了期限的帳戶是 3 次）就變成 `failed`。
"""

import re
import uuid
from datetime import datetime, timedelta
from enum import StrEnum

from sqlalchemy.orm import Session

from app.core.timeframes import ensure_utc
from app.models import StrategyVersion, TradingAccount, TradingStrategy
from app.modules.backtesting.config import BacktestSpec
from app.modules.paper_trading.strategy import strategy_dict, strategy_fingerprint
from app.repositories.trading import (
    last_closed_candle_close,
    latest_version_number_stmt,
    strategy_stmt,
    strategy_version_stmt,
)
from app.services.backtest_jobs import cost_problem
from app.services.backtest_source import (
    BacktestSourceError,
    contract_spec,
    load_start,
    require_symbols,
)

TICK_TASK = "paper_trading.tick"
TICK_ALL_TASK = "paper_trading.tick_all"
SESSION_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
MAX_ERROR_MESSAGE_LENGTH = 1000


class PaperStatus(StrEnum):
    RUNNING = "running"
    STOPPING = "stopping"
    STOPPED = "stopped"
    FAILED = "failed"


class StopReason(StrEnum):
    REQUESTED = "requested"
    EXPIRED = "expired"
    DEPLETED = "depleted"


ACTIVE = frozenset({PaperStatus.RUNNING.value, PaperStatus.STOPPING.value})


class PaperSessionError(Exception):
    """可以直接告訴使用者的模擬交易錯誤（訊息不含內部細節）。"""


class PaperSessionNotFoundError(LookupError):
    pass


class PaperAlreadyTickingError(RuntimeError):
    """同一個帳戶正由另一個執行者處理中。"""


def paper_cost_problem(spec: BacktestSpec) -> str | None:
    """模擬交易與回測一樣必須包含手續費與滑價；設定把它們關掉時回傳原因。"""
    problem = cost_problem(spec)
    return problem.replace("回測", "模擬交易") if problem else None


def projected_bars(spec: BacktestSpec) -> int:
    """到期限那一刻，一次重算要讀取幾根 K 線（`spec` 的範圍是帳戶的整段期間：開始 ～ 期限）。

    每一次處理都從帳戶開始的那一刻重算，所以要讀取的 K 線隨時間變多，到期限時最多。
    """
    per_symbol = sum(
        (spec.end - load_start(spec, timeframe)) // timeframe.delta
        for timeframe in spec.data_timeframes
    )
    return per_symbol * len(spec.symbols)


def bar_budget_problem(spec: BacktestSpec, *, max_bars: int) -> str | None:
    """這份設定跑到期限以前會不會超過一次重算的上限；不會時是 None。

    超過上限的帳戶之後每一次處理都會失敗，所以在開始之前就要擋下來。
    """
    needed = projected_bars(spec)
    if needed <= max_bars:
        return None
    return (
        f"這個模擬交易到期限時，一次重算要讀取約 {needed} 根 K 線，超過上限 {max_bars} 根；"
        "請縮短 max_days、減少商品，或改用較大的撮合時間框架"
    )


def market_problem(session: Session, spec: BacktestSpec) -> str | None:
    """為什麼現在還不能用這份策略開始模擬交易（市場資料還沒準備好）；可以開始時是 None。

    行情更新只會把最新的幾根補進來：合約規格、以及每個要用到的時間框架的歷史 K 線，
    都必須先由一般的市場資料同步準備好。
    """
    try:
        symbols = require_symbols(session, spec)
        for symbol in symbols:
            contract_spec(symbol)
    except BacktestSourceError as exc:
        return str(exc)
    for symbol in symbols:
        for timeframe in sorted(spec.data_timeframes, key=lambda item: item.delta):
            if last_closed_candle_close(session, symbol.id, timeframe) is None:
                return (
                    f"{symbol.symbol} {timeframe.value} 沒有任何已收盤的 K 線：請先同步市場資料"
                    "（模擬交易只會把最新的幾根補進來，不會回補歷史）"
                )
    return None


def _strategy_version(
    session: Session, name: str, spec: BacktestSpec, requested_by: str
) -> StrategyVersion:
    """這份設定在這個策略名稱下的版本：設定相同就沿用，不同就是新的版本。"""
    strategy = session.scalar(strategy_stmt(name))
    if strategy is None:
        strategy = TradingStrategy(id=uuid.uuid4(), name=name, created_by=requested_by)
        session.add(strategy)
        session.flush()
    fingerprint = strategy_fingerprint(spec)
    existing = session.scalar(strategy_version_stmt(strategy.id, fingerprint))
    if existing is not None:
        return existing
    stored = strategy_dict(spec)
    versions = stored["versions"]
    model = spec.ai_filters[0] if spec.ai_filters else None
    version = StrategyVersion(
        id=uuid.uuid4(),
        strategy_id=strategy.id,
        version=(session.scalar(latest_version_number_stmt(strategy.id)) or 0) + 1,
        spec=stored,
        fingerprint=fingerprint,
        rule_version=versions["rule"],
        setup_version=versions["setup"],
        feature_version=versions["feature"],
        engine_version=versions["backtest"],
        model_id=uuid.UUID(model.model_id) if model else None,
        threshold=model.threshold if model else None,
        created_by=requested_by,
    )
    session.add(version)
    session.flush()
    return version


def create_account(
    session: Session,
    *,
    name: str,
    spec: BacktestSpec,
    now: datetime,
    max_days: int,
    requested_by: str,
) -> TradingAccount:
    """建立一個開始執行的模擬帳戶。設定在這裡就完整存下來，之後每一次重算用的都是這一份。

    開始的時刻是 `now` 之後第一根撮合 K 線的開盤時間：啟動之前已經發生的行情不會被交易。
    """
    if SESSION_NAME.fullmatch(name) is None:
        raise ValueError("名稱只能用英數字、底線、點、連字號（開頭必須是英數字），最多 64 個字元")
    problem = paper_cost_problem(spec)
    if problem:
        raise ValueError(problem)
    if max_days < 1:
        raise ValueError("max_days 必須至少 1 天")
    version = _strategy_version(session, name, spec, requested_by)
    started_at = spec.execution.timeframe.ceil(ensure_utc(now))
    initial = spec.account.initial_equity
    account = TradingAccount(
        id=uuid.uuid4(),
        name=name,
        strategy_version_id=version.id,
        status=PaperStatus.RUNNING.value,
        exchange=spec.exchange,
        symbols=list(spec.symbols),
        execution_timeframe=spec.execution.timeframe.value,
        initial_equity=initial,
        started_at=started_at,
        expires_at=started_at + timedelta(days=max_days),
        balance=initial,
        equity=initial,
        ticks=0,
        consecutive_failures=0,
        requested_by=requested_by,
    )
    session.add(account)
    session.flush()
    return account
