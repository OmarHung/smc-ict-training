"""市場資料測試用的建構工具與假的資料來源。"""

from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, datetime, timedelta

from app.core.timeframes import Timeframe
from app.modules.market_data.errors import ProviderUnavailableError
from app.modules.market_data.provider import CapabilityInfo, DataCapability
from app.modules.market_data.types import (
    BookLevel,
    Candle,
    FundingRate,
    InstrumentSpec,
    OpenInterestPoint,
    OrderBookSnapshot,
    Ticker,
)

T0 = datetime(2026, 1, 1, tzinfo=UTC)


def make_candle(
    index: int, timeframe: Timeframe = Timeframe.H1, *, base: datetime = T0, **overrides: object
) -> Candle:
    """第 `index` 根 K 線；價格隨 index 平移，方便在測試中辨識。"""
    price = 100.0 + index
    candle = Candle(
        open_time=base + index * timeframe.delta,
        open=price,
        high=price + 5,
        low=price - 5,
        close=price + 1,
        volume=10.0,
        is_closed=True,
    )
    return replace(candle, **overrides)  # type: ignore[arg-type]


def make_spec(symbol: str = "BTC-USDT-SWAP") -> InstrumentSpec:
    return InstrumentSpec(
        symbol=symbol,
        market_type="swap",
        base_asset="BTC",
        quote_asset="USDT",
        settle_asset="USDT",
        contract_value=0.01,
        contract_value_currency="BTC",
        contract_multiplier=1.0,
        tick_size=0.1,
        lot_size=0.01,
        min_order_size=0.01,
        max_leverage=100.0,
        listed_at=datetime(2019, 11, 12, tzinfo=UTC),
        raw={"instId": symbol},
    )


class FakeProvider:
    """可程式化的假資料來源：可指定 K 線內容、每頁筆數，以及在第幾次呼叫後開始失敗。"""

    code = "fake"

    def __init__(
        self,
        candles: list[Candle] | None = None,
        *,
        page_size: int = 100,
        fail_on_calls: set[int] | None = None,
    ) -> None:
        self.candles = sorted(candles or [], key=lambda c: c.open_time)
        self.max_candles_per_request = page_size
        self.fail_on_calls = fail_on_calls or set()
        self.candle_requests: list[datetime | None] = []
        self.funding = [
            FundingRate(T0 + timedelta(hours=8 * i), 0.0001 * (i + 1), 0.0001 * (i + 1))
            for i in range(6)
        ]

    def capabilities(self) -> Mapping[DataCapability, CapabilityInfo]:
        return {capability: CapabilityInfo(True) for capability in DataCapability}

    def fetch_candles(
        self, symbol: str, timeframe: Timeframe, *, end: datetime | None, limit: int
    ) -> list[Candle]:
        self.candle_requests.append(end)
        if len(self.candle_requests) in self.fail_on_calls:
            raise ProviderUnavailableError("模擬連線中斷")
        older = [c for c in self.candles if end is None or c.open_time < end]
        return older[-limit:]

    def fetch_instrument(self, symbol: str) -> InstrumentSpec:
        return make_spec(symbol)

    def fetch_funding_rates(
        self, symbol: str, *, end: datetime | None, limit: int
    ) -> list[FundingRate]:
        older = [r for r in self.funding if end is None or r.funding_time < end]
        return older[-limit:]

    def fetch_open_interest(self, symbol: str) -> OpenInterestPoint:
        return OpenInterestPoint(T0, 1000.0, 10.0, 500_000.0)

    def fetch_order_book(self, symbol: str, depth: int) -> OrderBookSnapshot:
        return OrderBookSnapshot(
            timestamp=T0,
            bids=(BookLevel(99.9, 5.0), BookLevel(99.8, 7.0)),
            asks=(BookLevel(100.1, 4.0), BookLevel(100.2, 6.0)),
        )

    def fetch_ticker(self, symbol: str) -> Ticker:
        return Ticker(T0, 99.9, 5.0, 100.1, 4.0, 100.0)
