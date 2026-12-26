"""Market Data API 的 request / response schema。"""

import uuid
from datetime import UTC, datetime
from typing import Annotated, Any, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from app.core.timeframes import Timeframe, parse_timeframe
from app.schemas.common import (
    EXCHANGE_PATTERN,
    MAX_EXCHANGE_LENGTH,
    MAX_SYMBOL_LENGTH,
    SYMBOL_PATTERN,
    SupportedTime,
)
from app.services.market_sync import SyncDataType, SyncMode

MAX_SYMBOLS_PER_REQUEST = 20
REQUESTABLE_SYNC_MODES = frozenset({SyncMode.BACKFILL, SyncMode.INCREMENTAL})
SymbolCode = Annotated[
    str, StringConstraints(min_length=1, max_length=MAX_SYMBOL_LENGTH, pattern=SYMBOL_PATTERN)
]


class SymbolOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    exchange: str
    symbol: str
    market_type: str
    base_asset: str | None
    quote_asset: str | None
    settle_asset: str | None
    contract_value: float | None
    contract_value_currency: str | None
    contract_multiplier: float | None
    tick_size: float | None
    lot_size: float | None
    min_order_size: float | None
    max_leverage: float | None
    listed_at: datetime | None
    spec_synced_at: datetime | None
    is_active: bool


class CandleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    open_time: datetime
    close_time: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float
    quote_volume: float | None
    is_closed: bool


class SyncRequest(BaseModel):
    """建立同步工作。每個「標的 × 資料類型（× 時間框架）」會產生一個獨立的工作。"""

    # 打錯的欄位名稱要被拒絕，不可以默默忽略後改用預設值
    model_config = ConfigDict(extra="forbid")

    exchange: str | None = Field(
        default=None,
        min_length=1,
        max_length=MAX_EXCHANGE_LENGTH,
        pattern=EXCHANGE_PATTERN,
        description="省略時使用預設交易所",
    )
    symbols: list[SymbolCode] = Field(min_length=1, max_length=MAX_SYMBOLS_PER_REQUEST)
    timeframes: list[Timeframe] = Field(default_factory=list, max_length=len(Timeframe))
    data_types: list[SyncDataType] = Field(
        default_factory=lambda: [SyncDataType.INSTRUMENT, SyncDataType.CANDLES],
        min_length=1,
        max_length=len(SyncDataType),
    )
    mode: SyncMode = SyncMode.BACKFILL
    start: SupportedTime | None = None
    end: SupportedTime | None = None

    @field_validator("timeframes", mode="before")
    @classmethod
    def _parse_timeframes(cls, value: Any) -> Any:
        if isinstance(value, list):
            return [parse_timeframe(item) if isinstance(item, str) else item for item in value]
        return value

    @field_validator("symbols", "timeframes", "data_types", mode="after")
    @classmethod
    def _drop_duplicates(cls, value: list[Any]) -> list[Any]:
        """重複的項目只會產生完全相同的工作，保留第一次出現的順序即可。"""
        return list(dict.fromkeys(value))

    @model_validator(mode="after")
    def _check_consistency(self) -> Self:
        if self.mode not in REQUESTABLE_SYNC_MODES:
            raise ValueError("mode 只能是 backfill 或 incremental")
        if SyncDataType.CANDLES in self.data_types and not self.timeframes:
            raise ValueError("同步 K 線時必須指定至少一個 timeframe")
        if self.mode == SyncMode.BACKFILL and self.start is None:
            raise ValueError("回補（backfill）必須指定 start")
        if self.mode == SyncMode.INCREMENTAL and self.start is not None:
            raise ValueError("增量同步（incremental）的起點由系統決定，不接受 start")
        if self.start and self.start > datetime.now(UTC):
            raise ValueError("start 不可以晚於現在")
        if self.start and self.end and self.end <= self.start:
            raise ValueError("end 必須晚於 start")
        return self


class SyncJobOut(BaseModel):
    id: uuid.UUID
    exchange: str
    symbol: str
    data_type: str
    timeframe: str | None
    mode: str
    status: str
    range_start: datetime | None
    range_end: datetime | None
    progress_cursor: datetime | None
    rows_fetched: int
    rows_inserted: int
    rows_updated: int
    rows_rejected: int
    attempts: int
    error_message: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class CoverageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    exchange: str
    symbol: str
    timeframe: str
    first_open_time: datetime
    last_open_time: datetime
    total_rows: int
    closed_rows: int


class QualityReportOut(BaseModel):
    id: int
    exchange: str
    symbol: str
    data_type: str
    timeframe: str | None
    sync_job_id: uuid.UUID | None
    range_start: datetime
    range_end: datetime
    checked_at: datetime
    status: str
    total_rows: int
    expected_rows: int
    missing_count: int
    duplicate_count: int
    invalid_count: int
    unclosed_count: int
    gaps: list[dict[str, Any]]
    issues: list[dict[str, Any]]


class CapabilityOut(BaseModel):
    capability: str
    supported: bool
    note: str
