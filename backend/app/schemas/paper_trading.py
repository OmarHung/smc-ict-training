"""Paper Trading API 的 request / response schema。

模擬交易只讀取公開的市場資料，成交全部是模擬的；撮合方式、交易成本與回測完全相同。
**所有金額、報酬率與 R 都已扣除交易成本**（手續費、滑價與點差、資金費率），除非欄位名稱帶
`gross`。帳戶的內容是「處理到 `as_of` 那一刻」的樣子，不是此刻的即時報價。
"""

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.backtest import BacktestOptionsOut

PAPER_NAME_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$"
MAX_DAYS_ACCEPTED = 3_650


class PaperStartRequest(BaseModel):
    """開始一個模擬交易。

    不認得的欄位會被拒絕。`spec` 是策略設定：與回測設定相同，但**不含 `start` 與 `end`**
    （開始時間是啟動當下由系統決定的）。內容由同一套規則嚴格檢查（見 PAPER_TRADING.md）。
    """

    model_config = ConfigDict(extra="forbid")

    name: str = Field(
        pattern=PAPER_NAME_PATTERN,
        description="名稱，也是策略的名稱：同名、設定相同的沿用同一個策略版本，設定不同就是新的版本",
    )
    spec: dict[str, Any] = Field(
        description="策略設定：exchange、symbols、definitions，以及 execution、management、"
        "account、risk、decision、ai_filters（最多一個模型）等"
    )
    max_days: int | None = Field(
        default=None,
        ge=1,
        le=MAX_DAYS_ACCEPTED,
        description="最多進行幾天，到期自動停止；省略時使用預設值。上限見 `/paper-trading/options`",
    )


class PaperStopRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: uuid.UUID | None = Field(
        default=None, description="要停止哪一個；省略時停止唯一進行中的那一個"
    )


class PaperStrategyOut(BaseModel):
    """這個模擬交易使用的策略版本（設定完整存在 `strategy_versions`，之後不會改變）。"""

    name: str
    version: int
    version_id: uuid.UUID
    fingerprint: str = Field(description="策略設定（含各模組版本）的雜湊；相同代表設定完全相同")
    rule_version: str
    setup_version: str
    feature_version: str
    engine_version: str = Field(description="撮合引擎的版本，與回測的 backtest_version 相同")
    model_id: uuid.UUID | None = Field(description="用來過濾 Setup 的模型；純規則策略沒有")
    threshold: float | None = Field(description="模型分數的下限")


class PaperSessionOut(BaseModel):
    id: uuid.UUID
    name: str
    mode: str = Field(description="固定是 `paper`：本系統沒有實盤下單")
    status: str = Field(description="running / stopping / stopped / failed")
    stop_reason: str | None = Field(
        description="停止的原因：requested（使用者停止）/ expired（到期）/ depleted（權益歸零）"
    )
    exchange: str
    symbols: list[str]
    execution_timeframe: str
    strategy: PaperStrategyOut
    initial_equity: float
    balance: float = Field(description="已實現的餘額（扣掉所有成本）")
    equity: float = Field(description="餘額加上未實現損益")
    total_return_pct: float
    started_at: datetime = Field(description="從這一刻開始交易：啟動之後第一根撮合 K 線的開盤時間")
    expires_at: datetime = Field(description="到這一刻自動停止")
    as_of: datetime | None = Field(
        description="已經處理到哪一刻（那一刻以前的 K 線與資金費率都已經收齊）；"
        "還沒處理過任何一根時是空值"
    )
    waiting_for: str | None = Field(description="正在等哪一筆還沒到的市場資料")
    ticks: int = Field(description="已經處理過幾次")
    last_tick_at: datetime | None
    last_advanced_at: datetime | None = Field(description="最近一次有新的 K 線被處理的時間")
    consecutive_failures: int = Field(
        description="連續幾次處理失敗（重算或寫入出錯；行情來源暫時連不上不算）。成功一次就歸零；"
        "到達上限時帳戶變成 failed"
    )
    error_message: str | None = Field(
        description="最近一次處理遇到的問題；failed 時是不能繼續的原因"
    )
    requested_by: str
    stop_requested_by: str | None
    stop_requested_at: datetime | None
    created_at: datetime
    stopped_at: datetime | None


class PaperModelOut(BaseModel):
    id: uuid.UUID
    name: str
    version: int
    task: str
    algorithm: str
    passed_gates: bool = Field(
        description="模型有沒有通過啟用門檻（在測試集上比基準好）。沒有通過的模型只能當作研究"
    )


class PaperSessionDetailOut(PaperSessionOut):
    spec: dict[str, Any] = Field(description="完整的策略設定（含補上的預設值與各模組版本）")
    model: PaperModelOut | None
    snapshot: dict[str, Any] | None = Field(
        description="帳戶在 as_of 的樣子：餘額、權益、已實現與未實現損益、當日損益、"
        "保證金、曝險與風險狀態"
    )
    performance: dict[str, Any] | None = Field(
        description="到 as_of 為止的績效報告（欄位與回測相同，已扣除成本）"
    )
    source_data: dict[str, Any] | None = Field(description="這次重算使用的市場資料摘要")
    warnings: list[str] = Field(description="對市場資料與模型的提醒")
    history_checksum: str | None = Field(
        description="已經記錄的歷史的雜湊；每次處理都會確認重算的結果與它一致"
    )


class _PositionFields(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    setup_id: str
    symbol: str
    definition: str
    model: str = Field(description="Setup 模型（例如 sweep_mss_fvg）")
    timeframe: str
    direction: str
    detected_at: datetime
    entry_time: datetime
    entry_price: float
    initial_contracts: float
    contracts: float = Field(description="目前還持有的張數（分批停利之後會變少）")
    notional: float
    initial_stop_loss: float
    stop_loss: float = Field(description="目前的停損（保本或移動停損之後會改變）")
    take_profit: float
    initial_risk: float = Field(description="1R 的金額")
    fees: float
    funding: float = Field(description="資金費率的淨支出（收到的是負數）")
    sessions: list[str]
    trend: str | None
    volatility: str | None
    scores: dict[str, float | None] = Field(description="模型名稱 → 進場決策當下的分數")
    notes: list[str]


class PaperPositionOut(_PositionFields):
    """還持有的部位。"""

    mark_price: float | None = Field(description="as_of 那一根的收盤價")
    unrealized_pnl: float | None = Field(description="以 mark_price 計算、還沒實現的損益")
    holding_deadline: datetime | None = Field(description="持有到這一刻還沒出場就以收盤價平倉")


class PaperTradeOut(_PositionFields):
    """已經出場的交易。"""

    sequence: int = Field(description="依出場的先後編號，從 1 開始")
    exit_time: datetime
    exit_price: float = Field(description="各次出場依張數加權的平均成交價")
    gross_pnl: float = Field(description="只看價格的損益，不扣任何成本")
    slippage_cost: float
    net_pnl: float = Field(description="gross_pnl − fees − slippage_cost − funding")
    r_gross: float
    r_net: float
    exit_reason: str = Field(
        description="出場的原因；`session_end` 代表模擬交易停止時以最後一根的收盤價平倉"
    )


class PaperSignalOut(BaseModel):
    """規則引擎偵測到的一個 Setup，以及當時的決策。沒有進場的也都留著。"""

    model_config = ConfigDict(from_attributes=True)

    setup_id: str
    symbol: str
    definition: str
    definition_version: str
    model: str
    timeframe: str
    direction: str
    setup_status: str = Field(description="規則引擎的判定：valid / rejected / excluded")
    detected_at: datetime
    expires_at: datetime
    action: str = Field(description="buy / sell（送出進場單）/ wait（帳戶狀態不允許）/ reject")
    reason: str | None = Field(description="沒有進場的原因；有進場時是空值")
    entry_price: float
    stop_loss: float
    take_profit: float
    contracts: float | None
    notional: float | None
    margin: float | None
    risk_amount: float | None = Field(description="這一筆打到停損會虧多少（含預估成本）")
    risk_budget: float | None
    score: float | None = Field(description="模型在這個 Setup 第一次出現時給的分數")
    threshold: float | None
    scored_by: str | None
    sessions: list[str]
    trend: str | None
    volatility: str | None


class PaperSignalDetailOut(PaperSignalOut):
    checks: list[dict[str, Any]] = Field(description="決策的每一項檢查與結果")
    risk_checks: list[dict[str, Any]] = Field(description="風險限制的每一項檢查與結果")
    setup: dict[str, Any] = Field(description="Setup 成立當下規則引擎的輸出（條件與依據）")
    features: dict[str, Any] | None = Field(description="決策當下的特徵（模型看到的內容）")


class PaperTradeDetailOut(PaperTradeOut):
    fills: list[dict[str, Any]] = Field(
        description="每一次成交：時間、種類、張數、成交價、參考價、手續費、是否為 taker"
    )
    signal: PaperSignalDetailOut | None = Field(description="進場當下的 Setup 與決策（為什麼進場）")


class PaperOrderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    setup_id: str
    symbol: str
    direction: str
    order_type: str
    price: float
    stop_loss: float
    take_profit: float
    contracts: float
    risk_amount: float
    submitted_at: datetime
    deadline: datetime = Field(description="到這一刻還沒成交就取消")
    status: str = Field(
        description="pending / filled / partially_filled / expired / invalidated / risk_limit / "
        "price_moved / session_end（模擬交易停止時取消）等"
    )
    closed_at: datetime | None


class PaperTransactionOut(BaseModel):
    """帳戶餘額的每一筆變動：成交（含手續費）與資金費率。"""

    model_config = ConfigDict(from_attributes=True)

    sequence: int
    time: datetime
    kind: str
    setup_id: str
    symbol: str
    contracts: float | None
    price: float | None = Field(description="成交價（已含滑價與點差）；資金費率沒有")
    reference_price: float | None = Field(description="沒有滑價時的價格")
    is_taker: bool | None
    fee: float
    rate: float | None = Field(description="資金費率（只有資金費率這一種有）")
    amount: float = Field(description="這一筆讓餘額增加多少（負數是減少）")
    note: str | None


class PaperPerformanceOut(BaseModel):
    session_id: uuid.UUID
    status: str
    as_of: datetime | None
    costs_included: bool = Field(
        description="績效是否已扣除交易成本。固定是 true：模擬交易一律計入手續費與滑價"
    )
    is_small_sample: bool = Field(
        description="已經出場的交易不到 30 筆：勝率、平均 R、報酬率的不確定性很大，"
        "不能當作策略有效或無效的證據"
    )
    snapshot: dict[str, Any] | None
    metrics: dict[str, Any] | None = Field(description="績效報告（欄位與回測相同）")
    warnings: list[str]


class PaperOptionsOut(BaseModel):
    strategy: BacktestOptionsOut = Field(
        description="策略設定可以選的內容與預設值（與回測相同，但不含 start / end）"
    )
    limits: dict[str, int]
    tick_interval_seconds: int = Field(description="排程每隔幾秒處理一次")
    live_trading_enabled: bool = Field(
        description="固定是 false：本系統沒有任何實盤下單的程式碼，所有成交都是模擬的"
    )
