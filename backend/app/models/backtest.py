"""回測：回測工作、每個策略的結果、逐筆交易、權益曲線與分組績效。

- `backtest_jobs`：一次回測的請求與執行狀態。完整的設定（商品、範圍、Setup 定義、撮合與成本、
  部位管理、風險限制、要比較的模型）在建立時就存下來；執行之後記下實際使用的市場資料與它的雜湊。
- `backtest_results`：一個工作裡的每一個策略各一筆——純規則的基準一定有，
  每一個 AI 過濾、每一份 LLM 審查各多一筆。存放完整的績效報告、與基準的比較，以及結果的雜湊。
- `backtest_trades`：逐筆交易，包含每一次成交、成本的拆分、進場當下的 Setup 與模型分數。
- `backtest_equity_curves`：畫圖用的權益曲線（壓縮過；最大回撤是用完整的曲線算的）。
- `backtest_metrics`：依方向、商品、定義、時段、市場狀態、月份、出場原因分組的績效。

所有金額與 R 都已扣除交易成本，除非欄位名稱帶 `gross` 或 `before_costs`。
回測完成之後內容不再更動；要換設定就建立新的回測。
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
from app.models.review import REVIEW_SET_FK
from app.models.training import ACTOR_LENGTH, MODEL_FK

JOB_FK = "backtest_jobs.id"
RESULT_FK = "backtest_results.id"
STAGE_LENGTH = 16
VARIANT_LENGTH = 64
LABEL_LENGTH = 128
SYMBOL_LENGTH = 64
KEY_LENGTH = 64
VERDICT_LENGTH = 32


class BacktestJob(Base):
    """一次回測的請求。成功之後會有一筆以上的 `backtest_results`。"""

    __tablename__ = "backtest_jobs"
    __table_args__ = (Index("ix_backtest_jobs_status_created", "status", "created_at"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="pending")
    name: Mapped[str] = mapped_column(String(NAME_LENGTH), nullable=False)
    # 完整的回測設定（含補上的預設值與各模組版本）；執行時用的就是這一份
    spec: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    spec_fingerprint: Mapped[str] = mapped_column(String(CHECKSUM_LENGTH), nullable=False)
    backtest_version: Mapped[str] = mapped_column(String(VERSION_LENGTH), nullable=False)
    exchange: Mapped[str] = mapped_column(String(32), nullable=False)
    symbols: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    # 只交易成立時間落在 [range_start, range_end) 的 Setup
    range_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    range_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # 執行到哪一步（loading / detecting / simulating / saving）；失敗時是失敗當下的那一步
    stage: Mapped[str | None] = mapped_column(String(STAGE_LENGTH))

    # ---- 用了哪些資料（執行完成後填入）----
    source_data: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # 所有輸入資料（K 線與資金費率）的雜湊：資料有任何不同，這個值就不同
    source_data_version: Mapped[str | None] = mapped_column(String(CHECKSUM_LENGTH))
    # 對整個回測（不分策略）的提醒：資料缺漏、資金費率涵蓋不足等
    warnings: Mapped[list[str] | None] = mapped_column(JSONB)

    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    error_message: Mapped[str | None] = mapped_column(Text)
    task_id: Mapped[str | None] = mapped_column(String(64))
    requested_by: Mapped[str] = mapped_column(String(ACTOR_LENGTH), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class BacktestResult(Base):
    """一個策略在這次回測裡的結果：純規則的基準，或加上一個模型門檻或一份 LLM 審查。"""

    __tablename__ = "backtest_results"
    __table_args__ = (
        UniqueConstraint("job_id", "variant", name="uq_backtest_results_job_variant"),
        UniqueConstraint("job_id", "position", name="uq_backtest_results_job_position"),
        CheckConstraint("trade_count >= 0", name="trade_count_not_negative"),
        # 基準沒有模型也沒有 LLM 審查；其他策略剛好有其中一個
        CheckConstraint(
            "is_baseline = (model_id IS NULL AND review_set_id IS NULL)",
            name="baseline_has_no_model",
        ),
        CheckConstraint(
            "model_id IS NULL OR review_set_id IS NULL", name="single_source_per_variant"
        ),
        # 結論是「與基準相比」：基準自己沒有，其他策略一定有
        CheckConstraint("is_baseline = (verdict IS NULL)", name="baseline_has_no_verdict"),
        CheckConstraint(
            "in_sample_trades BETWEEN 0 AND trade_count", name="in_sample_trades_within_trades"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    job_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(JOB_FK, ondelete="CASCADE"), nullable=False
    )
    # `rule`（純規則）、`ai:<model_id>` 或 `llm:<review_set_id>`
    variant: Mapped[str] = mapped_column(String(VARIANT_LENGTH), nullable=False)
    label: Mapped[str] = mapped_column(String(LABEL_LENGTH), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    is_baseline: Mapped[bool] = mapped_column(Boolean, nullable=False)
    # 回測用過的模型不可以刪除：結果的來源必須查得到
    model_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey(MODEL_FK, ondelete="RESTRICT"))
    threshold: Mapped[float | None] = mapped_column(Float)
    # 回測引用過的 LLM 審查同樣不可以刪除
    review_set_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey(REVIEW_SET_FK, ondelete="RESTRICT")
    )

    # ---- 清單與排序用的摘要（都已扣除成本；完整內容在 metrics）----
    trade_count: Mapped[int] = mapped_column(Integer, nullable=False)
    net_profit: Mapped[float] = mapped_column(Float, nullable=False)
    total_return_pct: Mapped[float] = mapped_column(Float, nullable=False)
    max_drawdown_pct: Mapped[float] = mapped_column(Float, nullable=False)
    win_rate: Mapped[float | None] = mapped_column(Float)
    profit_factor: Mapped[float | None] = mapped_column(Float)
    average_r: Mapped[float | None] = mapped_column(Float)
    sharpe: Mapped[float | None] = mapped_column(Float)

    # ---- 模型看過的期間（基準沒有這些）----
    # 與純規則基準相比的結論，只根據樣本外的期間：improved / worse / inconclusive /
    # insufficient_data
    verdict: Mapped[str | None] = mapped_column(String(VERDICT_LENGTH))
    # 模型看過的期間的結尾：這個時刻之後成立的 Setup，模型在訓練、校準或挑選門檻時都沒有
    # 看過；不知道界線時是 NULL。看過的期間的開頭（`in_sample_from`）記在 comparison 裡
    out_of_sample_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # 這個策略的交易裡，Setup 成立在模型看過的期間的筆數：這些交易的績效高估了模型的效果
    in_sample_trades: Mapped[int | None] = mapped_column(Integer)

    # 完整的績效報告（見 modules/backtesting/metrics.py）
    metrics: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    # 與純規則基準的比較（見 modules/backtesting/report.py）；基準自己是 NULL
    comparison: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # 每一筆成交、每一個權益點的雜湊：同一份設定加上同一批資料必須得到同一個值
    checksum: Mapped[str] = mapped_column(String(CHECKSUM_LENGTH), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class BacktestTrade(Base):
    """一筆完整的交易：一次進場，以及把它全部出場的一次或多次成交。"""

    __tablename__ = "backtest_trades"
    __table_args__ = (
        UniqueConstraint("result_id", "sequence", name="uq_backtest_trades_result_sequence"),
        Index("ix_backtest_trades_result_entry", "result_id", "entry_time"),
        CheckConstraint("contracts > 0", name="contracts_positive"),
        CheckConstraint("initial_risk > 0", name="initial_risk_positive"),
        CheckConstraint("exit_time >= entry_time", name="exit_not_before_entry"),
        CheckConstraint("entry_time > detected_at", name="entry_after_detection"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    result_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(RESULT_FK, ondelete="CASCADE"), nullable=False
    )
    # 依出場的先後編號，從 1 開始
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    # 規則引擎給 Setup 的識別碼：同一個 Setup 在資料集（detected_setups）裡是同一個值
    setup_id: Mapped[str] = mapped_column(String(32), nullable=False)
    symbol: Mapped[str] = mapped_column(String(SYMBOL_LENGTH), nullable=False)
    definition: Mapped[str] = mapped_column(String(NAME_LENGTH), nullable=False)
    model: Mapped[str] = mapped_column(String(NAME_LENGTH), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(8), nullable=False)
    direction: Mapped[str] = mapped_column(String(8), nullable=False)
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    entry_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    exit_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    entry_price: Mapped[float] = mapped_column(Float, nullable=False)
    # 各次出場依張數加權的平均成交價
    exit_price: Mapped[float] = mapped_column(Float, nullable=False)
    contracts: Mapped[float] = mapped_column(Float, nullable=False)
    notional: Mapped[float] = mapped_column(Float, nullable=False)
    stop_loss: Mapped[float] = mapped_column(Float, nullable=False)
    take_profit: Mapped[float] = mapped_column(Float, nullable=False)
    # 1R 的金額：進場成交價到最初停損的距離 × 部位大小
    initial_risk: Mapped[float] = mapped_column(Float, nullable=False)

    # ---- 損益：net_pnl = gross_pnl − fees − slippage_cost − funding ----
    gross_pnl: Mapped[float] = mapped_column(Float, nullable=False)
    fees: Mapped[float] = mapped_column(Float, nullable=False)
    slippage_cost: Mapped[float] = mapped_column(Float, nullable=False)
    # 資金費率的淨支出（收到的是負數）
    funding: Mapped[float] = mapped_column(Float, nullable=False)
    net_pnl: Mapped[float] = mapped_column(Float, nullable=False)
    r_gross: Mapped[float] = mapped_column(Float, nullable=False)
    r_net: Mapped[float] = mapped_column(Float, nullable=False)
    exit_reason: Mapped[str] = mapped_column(String(24), nullable=False)

    # ---- 進場當下的狀況（都是 Setup 成立時已經知道的）----
    sessions: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    trend: Mapped[str | None] = mapped_column(String(24))
    volatility: Mapped[str | None] = mapped_column(String(24))
    # 模型名稱 → 進場決策當下的分數；沒有使用模型時是空的
    scores: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    # Setup 成立時規則引擎的輸出（條件、依據的結構），讓這筆交易可以追溯到「為什麼進場」
    setup: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    # 每一次成交：時間、種類、張數、成交價、沒有滑價時的價格、手續費、是不是吃單
    fills: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    notes: Mapped[list[str]] = mapped_column(JSONB, nullable=False)


class BacktestEquityPoint(Base):
    """權益曲線上的一個點（一段時間的最後一刻）。"""

    __tablename__ = "backtest_equity_curves"
    __table_args__ = (
        UniqueConstraint("result_id", "time", name="uq_backtest_equity_curves_result_time"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    result_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(RESULT_FK, ondelete="CASCADE"), nullable=False
    )
    time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # 已實現的餘額（扣掉所有成本）
    balance: Mapped[float] = mapped_column(Float, nullable=False)
    # 餘額加上持倉的未實現損益：這一段最後的值，以及這一段之內的最低值
    equity: Mapped[float] = mapped_column(Float, nullable=False)
    equity_low: Mapped[float] = mapped_column(Float, nullable=False)
    # 這一段之內最深的回撤（%，相對於當時為止的最高權益）
    drawdown_pct: Mapped[float] = mapped_column(Float, nullable=False)


class BacktestMetric(Base):
    """一組交易的績效：`dimension` 是分組的方式，`key` 是那一組的名稱。"""

    __tablename__ = "backtest_metrics"
    __table_args__ = (
        UniqueConstraint(
            "result_id", "dimension", "key", name="uq_backtest_metrics_result_dimension_key"
        ),
        CheckConstraint("trades >= 0", name="trades_not_negative"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    result_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(RESULT_FK, ondelete="CASCADE"), nullable=False
    )
    # overall / direction / symbol / definition / session / trend / volatility / month / exit_reason
    dimension: Mapped[str] = mapped_column(String(24), nullable=False)
    key: Mapped[str] = mapped_column(String(KEY_LENGTH), nullable=False)
    trades: Mapped[int] = mapped_column(Integer, nullable=False)
    wins: Mapped[int] = mapped_column(Integer, nullable=False)
    losses: Mapped[int] = mapped_column(Integer, nullable=False)
    win_rate: Mapped[float | None] = mapped_column(Float)
    # 勝率的 95% Wilson 信賴區間：筆數少的時候區間很寬，勝率只能當作參考
    win_rate_low: Mapped[float | None] = mapped_column(Float)
    win_rate_high: Mapped[float | None] = mapped_column(Float)
    net_profit: Mapped[float] = mapped_column(Float, nullable=False)
    gross_profit_before_costs: Mapped[float] = mapped_column(Float, nullable=False)
    fees: Mapped[float] = mapped_column(Float, nullable=False)
    slippage: Mapped[float] = mapped_column(Float, nullable=False)
    funding: Mapped[float] = mapped_column(Float, nullable=False)
    profit_factor: Mapped[float | None] = mapped_column(Float)
    expectancy: Mapped[float | None] = mapped_column(Float)
    average_r: Mapped[float | None] = mapped_column(Float)
    average_r_before_costs: Mapped[float | None] = mapped_column(Float)
    total_r: Mapped[float] = mapped_column(Float, nullable=False)
    average_win_r: Mapped[float | None] = mapped_column(Float)
    average_loss_r: Mapped[float | None] = mapped_column(Float)
    average_holding_seconds: Mapped[float | None] = mapped_column(Float)
    # 筆數太少，統計量只能當作參考
    is_small_sample: Mapped[bool] = mapped_column(Boolean, nullable=False)
