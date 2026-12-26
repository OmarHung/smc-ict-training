"""Backtest API 的 request / response schema。

**所有金額、報酬率與 R 都已扣除交易成本**（手續費、滑價與點差、資金費率），除非欄位名稱帶
`gross` 或 `before_costs`。回測不接受把手續費或滑價設成 0 的設定。
"""

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

BACKTEST_NAME_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$"


class TradeOutcome(StrEnum):
    """交易清單的篩選：扣掉所有成本之後有沒有賺。"""

    WIN = "win"
    LOSS = "loss"


class BacktestRequest(BaseModel):
    """建立一個回測。

    不認得的欄位會被拒絕。`spec` 的內容由回測設定本身的規則嚴格檢查（見 BACKTESTING.md
    與 API_REFERENCE.md）。
    """

    model_config = ConfigDict(extra="forbid")

    name: str = Field(pattern=BACKTEST_NAME_PATTERN, description="回測的名稱（方便辨識，可以重複）")
    spec: dict[str, Any] = Field(
        description="回測設定：exchange、symbols、start、end、definitions，以及 execution、"
        "management、account、risk、decision、ai_filters、llm_reviews 等"
    )


class BacktestResultSummaryOut(BaseModel):
    """一個策略在這次回測裡的摘要。"""

    id: uuid.UUID
    variant: str = Field(
        description="`rule`（純規則的基準）、`ai:<model_id>`（加上模型門檻）或 "
        "`llm:<review_set_id>`（加上 LLM 審查）"
    )
    label: str
    is_baseline: bool
    model_id: uuid.UUID | None
    threshold: float | None = Field(description="模型分數的下限；基準與 LLM 審查沒有")
    decision_mode: str = Field(description="RULE_BASED / ML_ASSISTED / LLM_HYBRID")
    review_set_id: uuid.UUID | None = Field(description="引用的 LLM 審查；其他策略是空值")
    costs_included: bool = Field(
        description="績效是否已扣除交易成本。固定是 true：回測一律計入手續費與滑價"
    )
    trade_count: int
    is_small_sample: bool = Field(
        description="交易不到 30 筆：勝率、平均 R、報酬率的不確定性很大，"
        "不能當作策略有效或無效的證據"
    )
    net_profit: float
    total_return_pct: float
    max_drawdown_pct: float
    win_rate: float | None
    profit_factor: float | None = Field(description="沒有虧損的交易時沒有定義（空值）")
    average_r: float | None
    sharpe: float | None = Field(description="回測太短或權益沒有波動時不計算（空值）")
    verdict: str | None = Field(
        description="加上模型之後與純規則基準相比的結論：improved / worse / inconclusive / "
        "insufficient_data。**只根據樣本外的期間**；基準自己是空值"
    )
    out_of_sample_from: datetime | None = Field(
        description="模型看過的期間的結尾（資料集測試段的起點）：這個時刻之後成立的 Setup，"
        "模型在訓練、校準或挑選門檻時都沒有看過。看過的期間從哪裡開始見 "
        "comparison.in_sample_from。基準沒有；不知道界線時也是空值"
    )
    in_sample_trades: int | None = Field(
        description="這個策略的交易裡，Setup 成立在模型看過的期間的筆數："
        "comparison.in_sample_from（不知道時是最早）到 out_of_sample_from 之間。"
        "大於 0 代表上面的績效包含模型看過答案的期間，高估了模型的效果"
    )
    checksum: str = Field(description="結果的雜湊：同一份設定加上同一批資料必須相同")


class BacktestResultOut(BacktestResultSummaryOut):
    metrics: dict[str, Any] = Field(description="完整的績效報告（欄位見 BACKTESTING.md）")
    comparison: dict[str, Any] | None = Field(
        description="與純規則基準的比較（挑選的提升與信賴區間，分成整段回測與樣本外）；"
        "基準自己是空值。結論請看 verdict，提醒在 metrics.warnings"
    )


class BacktestJobOut(BaseModel):
    id: uuid.UUID
    status: str
    stage: str | None = Field(
        description="執行到哪一步：loading / detecting / simulating / saving。"
        "執行中是目前的階段，失敗時是失敗當下的階段，其餘狀態是空值"
    )
    name: str
    exchange: str
    symbols: list[str]
    range_start: datetime
    range_end: datetime
    spec_fingerprint: str
    backtest_version: str
    results: list[BacktestResultSummaryOut] = Field(
        description="每個策略的摘要，基準在最前面；還沒有成功時是空的"
    )
    attempts: int
    error_message: str | None
    requested_by: str
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class BacktestDetailOut(BacktestJobOut):
    spec: dict[str, Any] = Field(description="完整的回測設定（含補上的預設值與各模組版本）")
    source_data: dict[str, Any] | None = Field(
        description="實際使用的市場資料：每個商品每個時間框架的根數、起訖、缺漏與雜湊，"
        "以及資金費率與合約規格"
    )
    source_data_version: str | None
    warnings: list[str] = Field(description="對市場資料的提醒：缺漏、涵蓋範圍、資金費率")
    results: list[BacktestResultOut]  # type: ignore[assignment]


class BacktestTradeOut(BaseModel):
    sequence: int = Field(description="依出場的先後編號，從 1 開始")
    setup_id: str
    symbol: str
    definition: str
    model: str = Field(description="Setup 模型（例如 sweep_mss_fvg）")
    timeframe: str
    direction: str
    detected_at: datetime
    entry_time: datetime
    exit_time: datetime
    entry_price: float
    exit_price: float = Field(description="各次出場依張數加權的平均成交價")
    contracts: float
    notional: float
    stop_loss: float
    take_profit: float
    initial_risk: float = Field(description="1R 的金額")
    gross_pnl: float = Field(description="只看價格的損益，不扣任何成本")
    fees: float
    slippage_cost: float
    funding: float = Field(description="資金費率的淨支出（收到的是負數）")
    net_pnl: float = Field(description="gross_pnl − fees − slippage_cost − funding")
    r_gross: float
    r_net: float
    exit_reason: str
    sessions: list[str]
    trend: str | None
    volatility: str | None
    scores: dict[str, float | None] = Field(description="模型名稱 → 進場決策當下的分數")
    notes: list[str]


class BacktestTradeDetailOut(BacktestTradeOut):
    setup: dict[str, Any] = Field(description="Setup 成立當下規則引擎的輸出（條件與依據）")
    fills: list[dict[str, Any]] = Field(
        description="每一次成交：時間、種類、張數、成交價、沒有滑價時的價格、手續費、是不是吃單"
    )


class EquityPointOut(BaseModel):
    time: datetime
    balance: float = Field(description="已實現的餘額")
    equity: float = Field(description="餘額加上未實現損益：這一段最後的值")
    equity_low: float = Field(description="這一段之內最低的權益")
    drawdown_pct: float = Field(description="這一段之內最深的回撤（%）")


class GroupMetricOut(BaseModel):
    dimension: str
    key: str
    trades: int
    wins: int
    losses: int
    win_rate: float | None
    win_rate_low: float | None = Field(description="勝率 95% 信賴區間的下界")
    win_rate_high: float | None
    net_profit: float
    gross_profit_before_costs: float
    fees: float
    slippage: float
    funding: float
    profit_factor: float | None
    expectancy: float | None
    average_r: float | None
    average_r_before_costs: float | None
    total_r: float
    average_win_r: float | None
    average_loss_r: float | None
    average_holding_seconds: float | None
    is_small_sample: bool = Field(description="筆數太少，統計量只能當作參考")


class DefinitionOptionOut(BaseModel):
    name: str
    model: str
    timeframe: str
    bias_timeframes: list[str]


class BacktestOptionsOut(BaseModel):
    """建立回測時可以選的內容與預設值。"""

    backtest_version: str
    versions: dict[str, str]
    definitions: list[DefinitionOptionOut] = Field(description="內建的 Setup 定義")
    execution_timeframes: list[str]
    entry_orders: list[str]
    fill_rules: list[str]
    defaults: dict[str, Any] = Field(
        description="execution / management / account / risk / decision 各段的預設值"
    )
    limits: dict[str, Any]
    dimensions: list[str] = Field(description="分組績效可以用的維度")
