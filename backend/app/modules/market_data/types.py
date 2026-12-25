"""市場資料的領域型別。全部為不可變物件，時間一律為 UTC（tz-aware）。"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


@dataclass(frozen=True, slots=True)
class Candle:
    """一根 K 線。

    `volume` 為 base asset 數量（例如 BTC），跨交易所意義一致；
    `volume_contracts` 為合約張數，只有交易所有提供時才有值。
    """

    open_time: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float
    is_closed: bool
    volume_contracts: float | None = None
    quote_volume: float | None = None
    trade_count: int | None = None


@dataclass(frozen=True, slots=True)
class InstrumentSpec:
    """合約規格。所有數值都必須來自交易所，不可自行假設。"""

    symbol: str
    market_type: str
    base_asset: str | None
    quote_asset: str | None
    settle_asset: str | None
    contract_value: float | None
    contract_value_currency: str | None
    contract_multiplier: float | None
    tick_size: float
    lot_size: float
    min_order_size: float
    max_leverage: float | None
    listed_at: datetime | None
    raw: dict[str, Any] = field(default_factory=dict, compare=False)


@dataclass(frozen=True, slots=True)
class FundingRate:
    funding_time: datetime
    funding_rate: float
    realized_rate: float | None


@dataclass(frozen=True, slots=True)
class OpenInterestPoint:
    timestamp: datetime
    open_interest: float
    """合約張數。"""
    open_interest_base: float | None
    open_interest_usd: float | None


@dataclass(frozen=True, slots=True)
class BookLevel:
    price: float
    size: float


@dataclass(frozen=True, slots=True)
class OrderBookSnapshot:
    timestamp: datetime
    bids: tuple[BookLevel, ...]
    """由高到低排序，第一筆為最佳買價。"""
    asks: tuple[BookLevel, ...]
    """由低到高排序，第一筆為最佳賣價。"""


@dataclass(frozen=True, slots=True)
class Ticker:
    timestamp: datetime
    bid_price: float
    bid_size: float
    ask_price: float
    ask_size: float
    last_price: float
