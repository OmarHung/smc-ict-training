"""Analysis API 的 request / response schema。

時間欄位的意義（所有結果共用）：
- `candle_time`：型態發生在哪一根 K 線（開盤時間）。
- `confirmed_at`：這筆結果最早可以被知道的時刻。使用結果時只能用 `confirmed_at <= 當下` 的。
"""

import uuid
from datetime import datetime
from typing import Any, Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.timeframes import Timeframe, parse_timeframe
from app.schemas.common import (
    EXCHANGE_PATTERN,
    MAX_EXCHANGE_LENGTH,
    MAX_SYMBOL_LENGTH,
    SYMBOL_PATTERN,
)

# 分析範圍可接受的年份。極端的時間換算成 UTC 會超出可表示的範圍，在驗證階段就拒絕
MIN_YEAR = 2000
MAX_YEAR = 2100


class AnalysisRequest(BaseModel):
    """建立分析。每個時間框架產生一次獨立的分析。

    不認得的欄位會被拒絕：打錯欄位名稱（例如把 `start` 寫成 `from`）時，
    不可以默默忽略而對全部歷史執行分析。
    """

    model_config = ConfigDict(extra="forbid")

    exchange: str | None = Field(
        default=None,
        min_length=1,
        max_length=MAX_EXCHANGE_LENGTH,
        pattern=EXCHANGE_PATTERN,
        description="省略時使用預設交易所",
    )
    symbol: str = Field(min_length=1, max_length=MAX_SYMBOL_LENGTH, pattern=SYMBOL_PATTERN)
    timeframes: list[Timeframe] = Field(min_length=1, max_length=len(Timeframe))
    start: AwareDatetime | None = Field(
        default=None, description="只分析開盤時間 >= start 的 K 線；省略表示從最早的資料開始"
    )
    end: AwareDatetime | None = Field(
        default=None, description="只分析開盤時間 < end 的 K 線；省略表示到最新的已收盤 K 線"
    )
    config: dict[str, Any] | None = Field(
        default=None,
        description="規則設定；只需要列出想改的參數，其餘使用預設值。不認得的參數會被拒絕",
    )

    @field_validator("timeframes", mode="before")
    @classmethod
    def _parse_timeframes(cls, value: Any) -> Any:
        if isinstance(value, list):
            return [parse_timeframe(item) if isinstance(item, str) else item for item in value]
        return value

    @field_validator("timeframes", mode="after")
    @classmethod
    def _drop_duplicates(cls, value: list[Timeframe]) -> list[Timeframe]:
        return list(dict.fromkeys(value))

    @field_validator("start", "end", mode="after")
    @classmethod
    def _reasonable_year(cls, value: datetime | None) -> datetime | None:
        if value is not None and not MIN_YEAR <= value.year < MAX_YEAR:
            raise ValueError(f"時間必須介於 {MIN_YEAR} 年與 {MAX_YEAR} 年之間")
        return value

    @model_validator(mode="after")
    def _check_range(self) -> Self:
        if self.start and self.end and self.end <= self.start:
            raise ValueError("end 必須晚於 start")
        return self


class TimeframeSummaryOut(BaseModel):
    """分析結束時的狀態摘要（各欄位的定義見 docs/concepts/SMC_RULES.md）。"""

    as_of: datetime | None
    bias: str | None
    internal_trend: str | None
    structure: str | None
    premium_discount: str | None
    range_position: float | None
    in_ote: bool | None
    liquidity_sweep: bool
    sweep_type: str | None
    mss: str | None
    displacement: str | None
    fvg: bool
    fvg_type: str | None
    active_sessions: list[str]


class AnalysisRunOut(BaseModel):
    id: uuid.UUID
    exchange: str
    symbol: str
    timeframe: str
    status: str
    range_start: datetime | None
    range_end: datetime | None
    rule_version: str
    config_fingerprint: str
    bars_processed: int
    first_bar_time: datetime | None
    last_bar_time: datetime | None
    analysed_until: datetime | None
    missing_bars: int
    input_checksum: str | None
    result_counts: dict[str, int] | None
    summary: TimeframeSummaryOut | None
    attempts: int
    error_message: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class AnalysisRunDetailOut(AnalysisRunOut):
    config: dict[str, Any]


class _Row(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class SwingOut(_Row):
    kind: str
    scope: str
    price: float
    label: str | None
    candle_time: datetime
    confirmed_at: datetime


class StructureBreakOut(_Row):
    kind: str
    scope: str
    direction: str
    level: float
    level_time: datetime
    candle_time: datetime
    confirmed_at: datetime
    trend_before: str | None
    with_displacement: bool
    after_sweep: bool


class DisplacementOut(_Row):
    direction: str
    candle_time: datetime
    confirmed_at: datetime
    body_atr: float
    body_ratio: float
    volume_ratio: float | None
    consecutive: int
    relative_body: float | None


class StructureOut(BaseModel):
    swings: list[SwingOut]
    breaks: list[StructureBreakOut]
    displacements: list[DisplacementOut]


class ZoneOut(BaseModel):
    """價格區域（FVG / Inverse FVG / Order Block / Breaker）。

    查詢帶 `as_of` 時，狀態與各個時間欄位都是「那個時刻已知」的內容；
    `fill_ratio` 只有分析結束時的值，查詢過去的時刻時為 null。
    """

    id: int
    kind: str
    direction: str
    top: float
    bottom: float
    midpoint: float
    invalidation_price: float
    candle_time: datetime
    confirmed_at: datetime
    status: str
    fill_ratio: float | None
    mitigated_at: datetime | None
    filled_at: datetime | None
    invalidated_at: datetime | None
    expired_at: datetime | None
    origin_zone_id: int | None
    with_displacement: bool | None
    scope: str | None = None
    break_kind: str | None = None
    with_fvg: bool | None = None


class LiquidityLevelOut(BaseModel):
    id: int
    side: str
    kind: str
    price: float
    upper: float
    lower: float
    label: str
    touches: int
    scope: str | None
    candle_time: datetime
    confirmed_at: datetime
    status: str
    raided_at: datetime | None
    swept_at: datetime | None


class LiquidityEventOut(_Row):
    level_id: int
    event_type: str
    side: str
    kind: str
    price: float
    label: str
    confirmed_at: datetime


class LiquidityOut(BaseModel):
    levels: list[LiquidityLevelOut]
    events: list[LiquidityEventOut]


class DealingRangeOut(_Row):
    low: float
    low_time: datetime
    high: float
    high_time: datetime
    direction: str
    equilibrium: float
    ote_low: float
    ote_high: float
    confirmed_at: datetime


class SessionOut(_Row):
    name: str
    category: str
    start_time: datetime
    end_time: datetime
    high: float
    low: float
    confirmed_at: datetime


class OpeningPriceOut(_Row):
    name: str
    candle_time: datetime
    price: float
    confirmed_at: datetime


class SessionsOut(BaseModel):
    sessions: list[SessionOut]
    opens: list[OpeningPriceOut]


class SnapshotTimeframeOut(TimeframeSummaryOut):
    run_id: uuid.UUID


class SnapshotOut(BaseModel):
    """多時間框架的標準化輸出：每個時間框架取最新一次完成的分析。

    各時間框架的 `as_of` 可能不同（分析的資料範圍不同）；`timestamp` 是其中最晚的一個。
    """

    symbol: str
    timestamp: datetime | None
    market_bias: str | None
    bias_timeframes: list[str]
    """決定 `market_bias` 的時間框架。"""
    timeframes: dict[str, SnapshotTimeframeOut]
