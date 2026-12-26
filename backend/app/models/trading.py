"""模擬交易（Paper Trading）：策略、帳戶，以及帳戶裡的訊號、進場單、部位、交易明細與權益。

- `trading_strategies` / `strategy_versions`：一份策略的每一個版本。版本存放完整的設定
  （商品、Setup 定義、規則設定、撮合與成本的假設、部位管理、風險限制、決策規則、模型與門檻），
  以及當時規則、Setup、特徵、撮合引擎的版本。設定不同就是不同的版本，版本建立之後不再更動。
- `trading_accounts`：一個模擬帳戶，就是一次模擬交易。只會是 `paper`——這個系統沒有實盤下單，
  資料庫也不接受其他值。帳戶記著它處理到哪一刻（`as_of`）、那一刻的餘額與權益，
  以及到那一刻為止所有紀錄的雜湊（`history_checksum`）。
- `trading_signals`：規則引擎提出的每一個 Setup 與決策引擎的決定——進場的、被拒絕的、
  因為帳戶狀態而沒有進場的都在裡面，連同每一項檢查的結果、當時的價位、張數與模型分數。
- `trading_orders`：每一個核准的決策下的進場單，以及它最後怎麼了。
- `trading_positions`：成交之後的部位：還持有的與已經出場的。
- `trading_transactions`：每一筆讓餘額改變的事（成交、資金費率）；`amount` 全部加起來
  就是「餘額 − 起始資金」。
- `trading_equity_points`：每一個有撮合 K 線收盤的時刻的餘額與權益。

所有金額都已經包含交易成本。模擬的成交只發生在已經收盤的 K 線上（見 `PAPER_TRADING.md`）。
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.dataset import CHECKSUM_LENGTH, NAME_LENGTH, VERSION_LENGTH
from app.models.training import ACTOR_LENGTH, MODEL_FK

STRATEGY_FK = "trading_strategies.id"
STRATEGY_VERSION_FK = "strategy_versions.id"
ACCOUNT_FK = "trading_accounts.id"
SYMBOL_LENGTH = 64
SETUP_ID_LENGTH = 32
STATUS_LENGTH = 24
REASON_LENGTH = 64
PAPER_MODE = "paper"


class TradingStrategy(Base):
    """一份策略（以名稱識別）。實際的內容在它的版本裡。"""

    __tablename__ = "trading_strategies"
    __table_args__ = (UniqueConstraint("name", name="uq_trading_strategies_name"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(NAME_LENGTH), nullable=False)
    created_by: Mapped[str] = mapped_column(String(ACTOR_LENGTH), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class StrategyVersion(Base):
    """策略的一個版本：完整的設定。建立之後不再更動；設定不同就是新的版本。"""

    __tablename__ = "strategy_versions"
    __table_args__ = (
        UniqueConstraint("strategy_id", "version", name="uq_strategy_versions_strategy_version"),
        UniqueConstraint(
            "strategy_id", "fingerprint", name="uq_strategy_versions_strategy_fingerprint"
        ),
        CheckConstraint("version >= 1", name="version_positive"),
        # 有模型就一定有門檻；沒有模型就沒有門檻
        CheckConstraint("(model_id IS NULL) = (threshold IS NULL)", name="model_has_threshold"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    strategy_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(STRATEGY_FK, ondelete="RESTRICT"), nullable=False
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    # 完整的設定（回測設定去掉時間範圍）：模擬交易每一次重算用的都是這一份
    spec: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    fingerprint: Mapped[str] = mapped_column(String(CHECKSUM_LENGTH), nullable=False)
    rule_version: Mapped[str] = mapped_column(String(VERSION_LENGTH), nullable=False)
    setup_version: Mapped[str] = mapped_column(String(VERSION_LENGTH), nullable=False)
    feature_version: Mapped[str] = mapped_column(String(VERSION_LENGTH), nullable=False)
    # 撮合引擎的版本：成交、成本與風險限制的規則（與回測是同一個引擎）
    engine_version: Mapped[str] = mapped_column(String(VERSION_LENGTH), nullable=False)
    # 模擬交易用過的模型不可以刪除：每一個決策的來源必須查得到
    model_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey(MODEL_FK, ondelete="RESTRICT"))
    threshold: Mapped[float | None] = mapped_column(Float)
    created_by: Mapped[str] = mapped_column(String(ACTOR_LENGTH), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class TradingAccount(Base):
    """一個模擬帳戶 = 一次模擬交易。"""

    __tablename__ = "trading_accounts"
    __table_args__ = (
        Index("ix_trading_accounts_status_created", "status", "created_at"),
        # 這個系統沒有實盤下單：帳戶只會是模擬的
        CheckConstraint(f"mode = '{PAPER_MODE}'", name="paper_only"),
        CheckConstraint("initial_equity > 0", name="initial_equity_positive"),
        CheckConstraint("expires_at > started_at", name="expires_after_start"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(NAME_LENGTH), nullable=False)
    mode: Mapped[str] = mapped_column(String(8), nullable=False, server_default=PAPER_MODE)
    strategy_version_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(STRATEGY_VERSION_FK, ondelete="RESTRICT"), nullable=False
    )
    # running / stopping（已要求停止，等下一次處理）/ stopped / failed
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="running")
    # stopped 的原因：requested / expired / depleted
    stop_reason: Mapped[str | None] = mapped_column(String(16))
    exchange: Mapped[str] = mapped_column(String(32), nullable=False)
    symbols: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    execution_timeframe: Mapped[str] = mapped_column(String(8), nullable=False)
    initial_equity: Mapped[float] = mapped_column(Float, nullable=False)

    # ---- 時間 ----
    # 只處理這個時刻之後收盤的撮合 K 線、這個時刻之後（含）成立的 Setup
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # 處理到這個時刻就自動停止
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # 已經處理到的時刻（撮合 K 線的收盤時間）；還沒處理過任何一根時是 NULL
    as_of: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # 已經該有、但還沒進資料庫的市場資料——它擋住了更晚的時刻
    waiting_for: Mapped[str | None] = mapped_column(Text)

    # ---- as_of 那一刻的帳戶 ----
    balance: Mapped[float] = mapped_column(Float, nullable=False)
    equity: Mapped[float] = mapped_column(Float, nullable=False)
    # 完整的帳戶快照（損益、當日損益、曝險、風險狀態；見 modules/paper_trading/account.py）
    snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # 已經出場的交易的績效（與回測報告相同的算法）
    performance: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # 到 as_of 為止所有紀錄的雜湊：下一次重算必須得到同一個值，否則帳戶標記為 failed
    history_checksum: Mapped[str | None] = mapped_column(String(CHECKSUM_LENGTH))
    # 最近一次重算實際讀了哪些市場資料
    source_data: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    warnings: Mapped[list[str] | None] = mapped_column(JSONB)

    # ---- 執行的情況 ----
    ticks: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    last_tick_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # 最近一次 as_of 往前推進的時間
    last_advanced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # 連續幾次處理失敗（重算或寫入出錯；行情來源暫時連不上不算）。成功一次就歸零，到上限就 failed
    consecutive_failures: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    error_message: Mapped[str | None] = mapped_column(Text)

    requested_by: Mapped[str] = mapped_column(String(ACTOR_LENGTH), nullable=False)
    stop_requested_by: Mapped[str | None] = mapped_column(String(ACTOR_LENGTH))
    stop_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    stopped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TradingSignal(Base):
    """規則引擎提出的一個 Setup，以及決策引擎對它的決定。寫下之後不再更動。"""

    __tablename__ = "trading_signals"
    __table_args__ = (
        UniqueConstraint("account_id", "setup_id", name="uq_trading_signals_account_setup"),
        Index("ix_trading_signals_account_detected", "account_id", "detected_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(ACCOUNT_FK, ondelete="CASCADE"), nullable=False
    )
    # 規則引擎給 Setup 的識別碼：同一個 Setup 在資料集與回測裡是同一個值
    setup_id: Mapped[str] = mapped_column(String(SETUP_ID_LENGTH), nullable=False)
    symbol: Mapped[str] = mapped_column(String(SYMBOL_LENGTH), nullable=False)
    definition: Mapped[str] = mapped_column(String(NAME_LENGTH), nullable=False)
    definition_version: Mapped[str] = mapped_column(String(32), nullable=False)
    model: Mapped[str] = mapped_column(String(NAME_LENGTH), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(8), nullable=False)
    direction: Mapped[str] = mapped_column(String(8), nullable=False)
    # 規則引擎的判定：valid / rejected / excluded
    setup_status: Mapped[str] = mapped_column(String(16), nullable=False)
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    # ---- 決策 ----
    # buy / sell / wait（帳戶目前的狀態不允許）/ reject（這筆交易本身沒有通過檢查）
    action: Mapped[str] = mapped_column(String(8), nullable=False)
    # 沒有通過的那一項檢查；下單時是 NULL
    reason: Mapped[str | None] = mapped_column(String(REASON_LENGTH))
    # 依序做過的檢查（名稱、有沒有通過、說明）
    checks: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    # 風險引擎的每一項限制（走到風險引擎那一步才有）
    risk_checks: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    entry_price: Mapped[float] = mapped_column(Float, nullable=False)
    stop_loss: Mapped[float] = mapped_column(Float, nullable=False)
    take_profit: Mapped[float] = mapped_column(Float, nullable=False)
    # 算得出部位大小時才有
    contracts: Mapped[float | None] = mapped_column(Float)
    notional: Mapped[float | None] = mapped_column(Float)
    margin: Mapped[float | None] = mapped_column(Float)
    risk_amount: Mapped[float | None] = mapped_column(Float)
    risk_budget: Mapped[float | None] = mapped_column(Float)
    # 模型的分數與當時的門檻；策略沒有模型時都是 NULL
    score: Mapped[float | None] = mapped_column(Float)
    threshold: Mapped[float | None] = mapped_column(Float)
    scored_by: Mapped[str | None] = mapped_column(String(128))

    # ---- 成立當下的狀況 ----
    sessions: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    trend: Mapped[str | None] = mapped_column(String(24))
    volatility: Mapped[str | None] = mapped_column(String(24))
    # 規則引擎的輸出（條件、依據的結構）
    setup: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    # 成立當下的特徵；規則引擎判定不成立的 Setup 沒有
    features: Mapped[dict[str, Any] | None] = mapped_column(JSONB)


class TradingOrder(Base):
    """一張模擬的進場單（連同成交之後要掛的停損與停利）。"""

    __tablename__ = "trading_orders"
    __table_args__ = (
        UniqueConstraint("account_id", "setup_id", name="uq_trading_orders_account_setup"),
        Index("ix_trading_orders_account_submitted", "account_id", "submitted_at"),
        CheckConstraint("contracts > 0", name="contracts_positive"),
        CheckConstraint("(status = 'pending') = (closed_at IS NULL)", name="pending_is_not_closed"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(ACCOUNT_FK, ondelete="CASCADE"), nullable=False
    )
    setup_id: Mapped[str] = mapped_column(String(SETUP_ID_LENGTH), nullable=False)
    symbol: Mapped[str] = mapped_column(String(SYMBOL_LENGTH), nullable=False)
    direction: Mapped[str] = mapped_column(String(8), nullable=False)
    # limit / market / stop
    order_type: Mapped[str] = mapped_column(String(8), nullable=False)
    # 限價單的掛單價、觸價單的觸發價；市價單是下單當下的價格
    price: Mapped[float] = mapped_column(Float, nullable=False)
    stop_loss: Mapped[float] = mapped_column(Float, nullable=False)
    take_profit: Mapped[float] = mapped_column(Float, nullable=False)
    contracts: Mapped[float] = mapped_column(Float, nullable=False)
    risk_amount: Mapped[float] = mapped_column(Float, nullable=False)
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # 只有在這個時刻之前（含）收盤的 K 線可以成交
    deadline: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # pending，或它的結局：filled / partially_filled / expired / invalidated / risk_limit /
    # target_before_entry / stop_before_entry / price_moved / insufficient_margin / session_end
    status: Mapped[str] = mapped_column(String(STATUS_LENGTH), nullable=False)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TradingPosition(Base):
    """成交之後的部位。還持有時有市價與未實現損益；出場之後有完整的損益拆分。"""

    __tablename__ = "trading_positions"
    __table_args__ = (
        UniqueConstraint("account_id", "setup_id", name="uq_trading_positions_account_setup"),
        Index("ix_trading_positions_account_status", "account_id", "status", "entry_time"),
        CheckConstraint("status IN ('open', 'closed')", name="status_known"),
        CheckConstraint("(status = 'closed') = (exit_time IS NOT NULL)", name="closed_has_exit"),
        CheckConstraint("(status = 'closed') = (sequence IS NOT NULL)", name="closed_has_sequence"),
        CheckConstraint("initial_contracts > 0", name="initial_contracts_positive"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(ACCOUNT_FK, ondelete="CASCADE"), nullable=False
    )
    setup_id: Mapped[str] = mapped_column(String(SETUP_ID_LENGTH), nullable=False)
    symbol: Mapped[str] = mapped_column(String(SYMBOL_LENGTH), nullable=False)
    definition: Mapped[str] = mapped_column(String(NAME_LENGTH), nullable=False)
    model: Mapped[str] = mapped_column(String(NAME_LENGTH), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(8), nullable=False)
    direction: Mapped[str] = mapped_column(String(8), nullable=False)
    status: Mapped[str] = mapped_column(String(8), nullable=False)
    # 依出場的先後編號，從 1 開始；還持有時是 NULL
    sequence: Mapped[int | None] = mapped_column(Integer)
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    entry_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    entry_price: Mapped[float] = mapped_column(Float, nullable=False)
    initial_contracts: Mapped[float] = mapped_column(Float, nullable=False)
    # 還沒出場的張數；已經出場的是 0
    contracts: Mapped[float] = mapped_column(Float, nullable=False)
    # 以進場成交價、進場的張數計算的名目價值
    notional: Mapped[float] = mapped_column(Float, nullable=False)
    initial_stop_loss: Mapped[float] = mapped_column(Float, nullable=False)
    # 目前的停損（保本或移動停損可能已經移動過它）；已經出場的是進場時的停損
    stop_loss: Mapped[float] = mapped_column(Float, nullable=False)
    take_profit: Mapped[float] = mapped_column(Float, nullable=False)
    # 1R 的金額：進場成交價到最初停損的距離 × 進場的張數
    initial_risk: Mapped[float] = mapped_column(Float, nullable=False)

    # ---- 還持有時 ----
    # 最後一根撮合 K 線的收盤價，以及用它算的未實現損益（不含之後出場的成本）
    mark_price: Mapped[float | None] = mapped_column(Float)
    unrealized_pnl: Mapped[float | None] = mapped_column(Float)
    # 持有到這個時刻還沒出場，就以當時的收盤價出場
    holding_deadline: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # ---- 到目前為止的成本（還持有時也有）----
    fees: Mapped[float] = mapped_column(Float, nullable=False)
    # 資金費率的淨支出（收到的是負數）
    funding: Mapped[float] = mapped_column(Float, nullable=False)

    # ---- 出場之後：net_pnl = gross_pnl − fees − slippage_cost − funding ----
    exit_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    exit_price: Mapped[float | None] = mapped_column(Float)
    gross_pnl: Mapped[float | None] = mapped_column(Float)
    slippage_cost: Mapped[float | None] = mapped_column(Float)
    net_pnl: Mapped[float | None] = mapped_column(Float)
    r_gross: Mapped[float | None] = mapped_column(Float)
    r_net: Mapped[float | None] = mapped_column(Float)
    # 最後一次出場的原因；`session_end` 是模擬交易停止時的強制平倉，不是策略自己的出場
    exit_reason: Mapped[str | None] = mapped_column(String(STATUS_LENGTH))

    sessions: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    trend: Mapped[str | None] = mapped_column(String(24))
    volatility: Mapped[str | None] = mapped_column(String(24))
    # 模型名稱 → 進場決策當下的分數
    scores: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    # 每一次成交：時間、種類、張數、成交價、沒有滑價時的價格、手續費、是不是吃單
    fills: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    notes: Mapped[list[str]] = mapped_column(JSONB, nullable=False)


class TradingTransaction(Base):
    """一筆讓餘額改變的事：一次成交，或一次資金費率結算。"""

    __tablename__ = "trading_transactions"
    __table_args__ = (
        UniqueConstraint("account_id", "sequence", name="uq_trading_transactions_account_sequence"),
        Index("ix_trading_transactions_account_time", "account_id", "time"),
        CheckConstraint("sequence >= 1", name="sequence_positive"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(ACCOUNT_FK, ondelete="CASCADE"), nullable=False
    )
    # 依時間先後編號，從 1 開始
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    # 那一根撮合 K 線的收盤時間（K 線之內的確切時刻不知道），或資金費率的結算時間
    time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # entry、出場的原因（stop_loss / take_profit / …/ session_end），或 funding
    kind: Mapped[str] = mapped_column(String(STATUS_LENGTH), nullable=False)
    setup_id: Mapped[str] = mapped_column(String(SETUP_ID_LENGTH), nullable=False)
    symbol: Mapped[str] = mapped_column(String(SYMBOL_LENGTH), nullable=False)
    # ---- 成交才有 ----
    contracts: Mapped[float | None] = mapped_column(Float)
    # 實際成交價（已含滑價與點差），以及沒有滑價與點差時的價格
    price: Mapped[float | None] = mapped_column(Float)
    reference_price: Mapped[float | None] = mapped_column(Float)
    is_taker: Mapped[bool | None] = mapped_column(Boolean)
    fee: Mapped[float] = mapped_column(Float, nullable=False)
    # ---- 資金費率才有 ----
    rate: Mapped[float | None] = mapped_column(Float)
    # 餘額的變化：進場是 −手續費；出場是平掉的張數的價差 − 手續費；資金費率是 −支付的金額
    amount: Mapped[float] = mapped_column(Float, nullable=False)
    note: Mapped[str | None] = mapped_column(Text)


class TradingEquityPoint(Base):
    """某一個時刻的餘額與權益（每一個有撮合 K 線收盤的時刻一筆）。"""

    __tablename__ = "trading_equity_points"
    __table_args__ = (
        UniqueConstraint("account_id", "time", name="uq_trading_equity_points_account_time"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(ACCOUNT_FK, ondelete="CASCADE"), nullable=False
    )
    time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    balance: Mapped[float] = mapped_column(Float, nullable=False)
    equity: Mapped[float] = mapped_column(Float, nullable=False)
