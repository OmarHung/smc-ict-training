"""OKX adapter 單元測試。

回應內容取自 2026-12-25 對 OKX 公開 API 的實際呼叫結果（僅保留必要欄位），
以 httpx.MockTransport 重播，不需要網路。
"""

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest

from app.adapters.exchanges.okx import OkxProvider
from app.core.timeframes import Timeframe
from app.modules.market_data.errors import (
    ProviderRequestError,
    ProviderUnavailableError,
    UnsupportedDataError,
)
from app.modules.market_data.provider import DataCapability
from app.modules.market_data.resilience import RetryPolicy

pytestmark = pytest.mark.unit

Handler = Callable[[httpx.Request], httpx.Response]

# 由新到舊（OKX 的排序），最新一根尚未收盤（confirm=0）
CANDLE_ROWS = [
    [
        "1798210800000",
        "49456.3",
        "49506.2",
        "49074.8",
        "49281",
        "615886.85",
        "6158.8685",
        "303548114.6",
        "0",
    ],
    [
        "1798207200000",
        "49300.1",
        "49500.0",
        "49250.0",
        "49456.3",
        "500000",
        "5000",
        "246000000",
        "1",
    ],
    [
        "1798203600000",
        "49100.0",
        "49350.5",
        "49050.0",
        "49300.1",
        "400000",
        "4000",
        "196000000",
        "1",
    ],
]

INSTRUMENT = {
    "instId": "BTC-USDT-SWAP",
    "instType": "SWAP",
    "baseCcy": "",
    "quoteCcy": "",
    "settleCcy": "USDT",
    "uly": "BTC-USDT",
    "instFamily": "BTC-USDT",
    "ctVal": "0.01",
    "ctValCcy": "BTC",
    "ctMult": "1",
    "tickSz": "0.1",
    "lotSz": "0.01",
    "minSz": "0.01",
    "lever": "100",
    "listTime": "1573557408000",
    "state": "live",
}


def ok(data: list[Any]) -> httpx.Response:
    return httpx.Response(200, json={"code": "0", "msg": "", "data": data})


class Recorder:
    """記錄送出的請求，並依序回傳預先準備的回應。"""

    def __init__(self, *responses: httpx.Response | Exception) -> None:
        self._responses = list(responses)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        response = self._responses.pop(0) if len(self._responses) > 1 else self._responses[0]
        if isinstance(response, Exception):
            raise response
        return response


def make_provider(handler: Handler, *, max_attempts: int = 3) -> tuple[OkxProvider, list[float]]:
    sleeps: list[float] = []
    provider = OkxProvider(
        client=httpx.Client(transport=httpx.MockTransport(handler), base_url="https://okx.test"),
        retry=RetryPolicy(max_attempts=max_attempts, base_delay=1.0, jitter=0.0),
        sleep=sleeps.append,
    )
    return provider, sleeps


def test_candles_are_parsed_and_returned_oldest_first() -> None:
    provider, _ = make_provider(Recorder(ok(CANDLE_ROWS)))

    candles = provider.fetch_candles("BTC-USDT-SWAP", Timeframe.H1, end=None, limit=3)

    assert [c.open_time for c in candles] == sorted(c.open_time for c in candles)
    newest = candles[-1]
    assert newest.open_time == datetime(2026, 12, 25, 15, 0, tzinfo=UTC)
    assert (newest.open, newest.high, newest.low, newest.close) == (
        49456.3,
        49506.2,
        49074.8,
        49281.0,
    )


def test_volume_fields_keep_their_distinct_meanings() -> None:
    provider, _ = make_provider(Recorder(ok(CANDLE_ROWS)))

    newest = provider.fetch_candles("BTC-USDT-SWAP", Timeframe.H1, end=None, limit=3)[-1]

    assert newest.volume == 6158.8685  # base asset（BTC）
    assert newest.volume_contracts == 615886.85  # 合約張數
    assert newest.quote_volume == 303548114.6  # USDT
    assert newest.trade_count is None  # OKX 不提供成交筆數，不可假造


# 2026-12-26 實際取得的 BTC-USDT 現貨 1H K 線：vol 是 BTC 數量，volCcy 與 volCcyQuote 都是 USDT 金額
SPOT_CANDLE_ROW = [
    "1798210800000",
    "49480.4",
    "49528",
    "49120",
    "49464.1",
    "347.06455833",
    "17121164.5115341",
    "17121164.5115341",
    "1",
]


def test_spot_candle_volume_is_the_base_asset_quantity() -> None:
    provider, _ = make_provider(Recorder(ok([SPOT_CANDLE_ROW])))

    (candle,) = provider.fetch_candles("BTC-USDT", Timeframe.H1, end=None, limit=1)

    assert candle.volume == 347.06455833  # BTC，不是 USDT 金額
    assert candle.volume_contracts is None  # 現貨沒有合約張數
    assert candle.quote_volume == 17121164.5115341


def test_unconfirmed_candle_is_marked_as_not_closed() -> None:
    provider, _ = make_provider(Recorder(ok(CANDLE_ROWS)))

    candles = provider.fetch_candles("BTC-USDT-SWAP", Timeframe.H1, end=None, limit=3)

    assert [c.is_closed for c in candles] == [True, True, False]


def test_candle_request_pages_backwards_using_the_after_parameter() -> None:
    recorder = Recorder(ok([]))
    provider, _ = make_provider(recorder)
    end = datetime(2026, 6, 1, tzinfo=UTC)

    provider.fetch_candles("BTC-USDT-SWAP", Timeframe.H1, end=end, limit=300)

    request = recorder.requests[0]
    assert request.url.path == "/api/v5/market/history-candles"
    assert dict(request.url.params) == {
        "instId": "BTC-USDT-SWAP",
        "bar": "1H",
        "limit": "300",
        "after": str(int(end.timestamp() * 1000)),
    }


def test_daily_timeframe_uses_the_utc_aligned_bar() -> None:
    """OKX 的 `1D` 以 UTC+8 對齊；系統的 1D 必須是 UTC 00:00 對齊，所以要用 `1Dutc`。"""
    recorder = Recorder(ok([]))
    provider, _ = make_provider(recorder)

    provider.fetch_candles("BTC-USDT-SWAP", Timeframe.D1, end=None, limit=10)

    assert recorder.requests[0].url.params["bar"] == "1Dutc"


def test_limit_is_capped_at_the_exchange_maximum() -> None:
    recorder = Recorder(ok([]))
    provider, _ = make_provider(recorder)

    provider.fetch_candles("BTC-USDT-SWAP", Timeframe.H1, end=None, limit=5000)

    assert recorder.requests[0].url.params["limit"] == str(provider.max_candles_per_request)


def test_instrument_spec_comes_from_the_exchange() -> None:
    provider, _ = make_provider(Recorder(ok([INSTRUMENT])))

    spec = provider.fetch_instrument("BTC-USDT-SWAP")

    assert (spec.contract_value, spec.contract_value_currency) == (0.01, "BTC")
    assert (spec.tick_size, spec.lot_size, spec.min_order_size) == (0.1, 0.01, 0.01)
    assert spec.max_leverage == 100.0
    assert (spec.base_asset, spec.quote_asset, spec.settle_asset) == ("BTC", "USDT", "USDT")
    assert spec.market_type == "swap"
    assert spec.listed_at == datetime(2019, 11, 12, 11, 16, 48, tzinfo=UTC)


def test_unknown_instrument_raises_a_request_error_without_retrying() -> None:
    recorder = Recorder(
        httpx.Response(
            200, json={"code": "51001", "msg": "Instrument ID doesn't exist.", "data": []}
        )
    )
    provider, sleeps = make_provider(recorder)

    with pytest.raises(ProviderRequestError) as excinfo:
        provider.fetch_candles("NOPE-USDT-SWAP", Timeframe.H1, end=None, limit=1)

    assert excinfo.value.code == "51001"
    assert len(recorder.requests) == 1
    assert sleeps == []


def test_rate_limit_response_is_retried_and_recovers() -> None:
    recorder = Recorder(
        httpx.Response(429, json={"code": "50011", "msg": "Too Many Requests"}), ok(CANDLE_ROWS)
    )
    provider, sleeps = make_provider(recorder)

    candles = provider.fetch_candles("BTC-USDT-SWAP", Timeframe.H1, end=None, limit=3)

    assert len(candles) == 3
    assert len(recorder.requests) == 2
    assert sleeps == [1.0]


def test_rate_limit_error_code_in_a_200_response_is_also_retried() -> None:
    recorder = Recorder(
        httpx.Response(200, json={"code": "50011", "msg": "Rate limit reached", "data": []}),
        ok(CANDLE_ROWS),
    )
    provider, _ = make_provider(recorder)

    assert len(provider.fetch_candles("BTC-USDT-SWAP", Timeframe.H1, end=None, limit=3)) == 3


def test_network_failures_are_retried_then_reported_as_unavailable() -> None:
    recorder = Recorder(httpx.ConnectError("連線中斷"))
    provider, sleeps = make_provider(recorder, max_attempts=3)

    with pytest.raises(ProviderUnavailableError):
        provider.fetch_candles("BTC-USDT-SWAP", Timeframe.H1, end=None, limit=3)

    assert len(recorder.requests) == 3
    assert sleeps == [1.0, 2.0]


def test_server_errors_are_retried() -> None:
    recorder = Recorder(httpx.Response(503, text="Service Unavailable"), ok(CANDLE_ROWS))
    provider, _ = make_provider(recorder)

    assert len(provider.fetch_candles("BTC-USDT-SWAP", Timeframe.H1, end=None, limit=3)) == 3


def test_malformed_payload_is_reported_as_a_request_error() -> None:
    provider, _ = make_provider(Recorder(ok([["not-a-timestamp", "1", "2"]])))

    with pytest.raises(ProviderRequestError):
        provider.fetch_candles("BTC-USDT-SWAP", Timeframe.H1, end=None, limit=1)


@pytest.mark.parametrize("body", [b"[1, 2]", b"null", b'"text"', b"5"])
def test_json_payload_that_is_not_an_object_is_reported_as_a_request_error(body: bytes) -> None:
    provider, _ = make_provider(Recorder(httpx.Response(200, content=body)))

    with pytest.raises(ProviderRequestError, match="格式"):
        provider.fetch_candles("BTC-USDT-SWAP", Timeframe.H1, end=None, limit=1)


def test_funding_rates_are_parsed_oldest_first() -> None:
    rows = [
        {"fundingTime": "1798185600000", "fundingRate": "-0.0000221", "realizedRate": "-0.0000221"},
        {"fundingTime": "1798156800000", "fundingRate": "0.0000210", "realizedRate": "0.0000210"},
    ]
    provider, _ = make_provider(Recorder(ok(rows)))

    rates = provider.fetch_funding_rates("BTC-USDT-SWAP", end=None, limit=100)

    assert [r.funding_time for r in rates] == [
        datetime(2026, 12, 25, 0, 0, tzinfo=UTC),
        datetime(2026, 12, 25, 8, 0, tzinfo=UTC),
    ]
    assert rates[-1].funding_rate == -0.0000221


def test_open_interest_snapshot_is_parsed() -> None:
    row = {
        "oi": "3498556.07",
        "oiCcy": "34985.5607",
        "oiUsd": "1724368315.78",
        "ts": "1798212785546",
    }
    provider, _ = make_provider(Recorder(ok([row])))

    point = provider.fetch_open_interest("BTC-USDT-SWAP")

    assert point.open_interest == 3498556.07
    assert point.open_interest_base == 34985.5607
    assert point.open_interest_usd == 1724368315.78


def test_order_book_levels_are_parsed_with_best_prices_first() -> None:
    book = {
        "ts": "1798212784861",
        "asks": [["49271.4", "1266.37", "0", "61"], ["49271.5", "10", "0", "2"]],
        "bids": [["49271.3", "370.42", "0", "32"], ["49271.2", "5", "0", "1"]],
    }
    provider, _ = make_provider(Recorder(ok([book])))

    snapshot = provider.fetch_order_book("BTC-USDT-SWAP", depth=2)

    assert (snapshot.asks[0].price, snapshot.asks[0].size) == (49271.4, 1266.37)
    assert (snapshot.bids[0].price, snapshot.bids[0].size) == (49271.3, 370.42)


def test_ticker_exposes_bid_and_ask() -> None:
    row = {"bidPx": "49271.3", "bidSz": "156.42", "askPx": "49271.4", "askSz": "1638.27"}
    provider, _ = make_provider(Recorder(ok([{**row, "last": "49271.4", "ts": "1798212784861"}])))

    ticker = provider.fetch_ticker("BTC-USDT-SWAP")

    assert (ticker.bid_price, ticker.ask_price) == (49271.3, 49271.4)


def test_capabilities_distinguish_supported_from_unsupported_data() -> None:
    provider, _ = make_provider(Recorder(ok([])))

    capabilities = provider.capabilities()

    assert capabilities[DataCapability.CANDLES].supported is True
    assert capabilities[DataCapability.FUNDING_RATE].supported is True
    assert "3 個月" in capabilities[DataCapability.FUNDING_RATE].note
    assert capabilities[DataCapability.LIQUIDATIONS].supported is False
    assert capabilities[DataCapability.LONG_SHORT_RATIO].supported is False
    assert set(capabilities) == set(DataCapability)


def test_unsupported_data_requests_fail_loudly_instead_of_returning_fake_data() -> None:
    provider, _ = make_provider(Recorder(ok([])))

    with pytest.raises(UnsupportedDataError):
        provider.fetch_liquidations("BTC-USDT-SWAP")
