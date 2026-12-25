"""市場資料來源的介面（Provider Interface）。

策略、規則引擎與同步流程只依賴這個介面；交易所專屬的行為全部封裝在 adapter 內。
新增交易所時只需要實作這個介面並註冊，不需要修改其他模組。
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol

from app.core.timeframes import Timeframe
from app.modules.market_data.types import (
    Candle,
    FundingRate,
    InstrumentSpec,
    OpenInterestPoint,
    OrderBookSnapshot,
    Ticker,
)


class DataCapability(StrEnum):
    CANDLES = "candles"
    INSTRUMENTS = "instruments"
    FUNDING_RATE = "funding_rate"
    OPEN_INTEREST = "open_interest"
    OPEN_INTEREST_HISTORY = "open_interest_history"
    LONG_SHORT_RATIO = "long_short_ratio"
    LIQUIDATIONS = "liquidations"
    ORDER_BOOK = "order_book"
    TICKER = "ticker"


@dataclass(frozen=True, slots=True)
class CapabilityInfo:
    supported: bool
    note: str = ""
    """限制或未支援的原因，例如「僅保留最近約 3 個月」。"""


class CandleSource(Protocol):
    """回補 K 線所需的最小介面。"""

    max_candles_per_request: int

    def fetch_candles(
        self, symbol: str, timeframe: Timeframe, *, end: datetime | None, limit: int
    ) -> list[Candle]:
        """回傳開盤時間早於 `end` 的最近 `limit` 根 K 線，由舊到新排序。

        `end=None` 代表從最新的 K 線開始（可能包含尚未收盤的那一根）。
        """
        ...


class MarketDataProvider(CandleSource, Protocol):
    code: str

    def capabilities(self) -> Mapping[DataCapability, CapabilityInfo]:
        """宣告每一種資料類型是否實際可取得。必須涵蓋所有 `DataCapability`。"""
        ...

    def fetch_instrument(self, symbol: str) -> InstrumentSpec: ...

    def fetch_funding_rates(
        self, symbol: str, *, end: datetime | None, limit: int
    ) -> list[FundingRate]:
        """回傳結算時間早於 `end` 的最近 `limit` 筆資金費率，由舊到新排序。"""
        ...

    def fetch_open_interest(self, symbol: str) -> OpenInterestPoint: ...

    def fetch_order_book(self, symbol: str, depth: int) -> OrderBookSnapshot: ...

    def fetch_ticker(self, symbol: str) -> Ticker: ...
