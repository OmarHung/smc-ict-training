"""OKX 公開市場資料 adapter（REST v5，唯讀，不需要 API Key）。

以下行為都是 2026-12-25 實際呼叫 API 驗證過的：

- `history-candles` 單次最多 300 根、由新到舊排序，並且會包含尚未收盤的當根 K 線（confirm=0）。
- `after=<ms>` 回傳開盤時間「早於」該時間的資料；只給 `before` 會回傳最新資料，
  不是緊接其後的資料，所以回補一律用 `after` 往回翻頁。
- `bar=1D` 以 UTC+8 對齊（16:00 UTC 開盤）；UTC 00:00 對齊必須用 `1Dutc`。
- 錯誤通常是 HTTP 200 搭配 `code != "0"`；回應標頭沒有 rate limit 資訊，需自行節流。
- 資金費率歷史只保留最近約 3 個月。
"""

import time
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any

import httpx

from app.core.timeframes import Timeframe, ensure_utc
from app.modules.market_data.errors import (
    ProviderRequestError,
    ProviderUnavailableError,
    UnsupportedDataError,
)
from app.modules.market_data.provider import CapabilityInfo, DataCapability
from app.modules.market_data.resilience import BlockingRateLimiter, RetryPolicy, call_with_retry
from app.modules.market_data.types import (
    BookLevel,
    Candle,
    FundingRate,
    InstrumentSpec,
    OpenInterestPoint,
    OrderBookSnapshot,
    Ticker,
)

OKX_BASE_URL = "https://www.okx.com"
REQUEST_TIMEOUT_SECONDS = 15.0
MAX_CANDLES_PER_REQUEST = 300
MAX_FUNDING_PER_REQUEST = 100
MAX_OPEN_INTEREST_PER_REQUEST = 100
MAX_ORDER_BOOK_DEPTH = 400

# 保守的節流設定：OKX 公告的公開端點上限多為每 2 秒 10–40 次（依 IP）。
DEFAULT_RATE_LIMIT_CALLS = 8
DEFAULT_RATE_LIMIT_PERIOD_SECONDS = 2.0
# rubik 統計端點的上限較低（每 2 秒 5 次）
STATS_RATE_LIMIT_CALLS = 3

SUCCESS_CODE = "0"
# 50001 服務暫停、50004 逾時、50011 限流、50013 系統忙碌、50026 系統錯誤
RETRYABLE_CODES = frozenset({"50001", "50004", "50011", "50013", "50026"})

_BAR_BY_TIMEFRAME: dict[Timeframe, str] = {
    Timeframe.M1: "1m",
    Timeframe.M5: "5m",
    Timeframe.M15: "15m",
    Timeframe.H1: "1H",
    Timeframe.H4: "4H",
    Timeframe.D1: "1Dutc",
}
# open-interest-history 不提供 1m
_OI_PERIOD_BY_TIMEFRAME = {tf: bar for tf, bar in _BAR_BY_TIMEFRAME.items() if tf != Timeframe.M1}

_MARKET_TYPE_BY_INST_TYPE = {"SWAP": "swap", "SPOT": "spot", "FUTURES": "futures"}

_CAPABILITIES: dict[DataCapability, CapabilityInfo] = {
    DataCapability.CANDLES: CapabilityInfo(
        True, "單次最多 300 根；1D 為 UTC 00:00 對齊；不提供成交筆數（trade count）"
    ),
    DataCapability.INSTRUMENTS: CapabilityInfo(True, "合約面值、Tick Size、最小下單量、最大槓桿"),
    DataCapability.FUNDING_RATE: CapabilityInfo(True, "OKX 只保留最近約 3 個月的歷史"),
    DataCapability.OPEN_INTEREST: CapabilityInfo(True, "目前快照"),
    DataCapability.OPEN_INTEREST_HISTORY: CapabilityInfo(
        True, "保留期間依週期而異（5m 僅數日、1H 約數月、1D 較長）；不提供 1m"
    ),
    DataCapability.ORDER_BOOK: CapabilityInfo(True, "僅即時快照，沒有歷史資料"),
    DataCapability.TICKER: CapabilityInfo(True, "僅即時快照（含 Bid / Ask），沒有歷史資料"),
    DataCapability.LONG_SHORT_RATIO: CapabilityInfo(False, "adapter 尚未實作"),
    DataCapability.LIQUIDATIONS: CapabilityInfo(False, "adapter 尚未實作"),
}


class _TransientError(Exception):
    """可重試的暫時性錯誤（僅在本模組內部使用）。"""


def _to_datetime(milliseconds: str | int) -> datetime:
    return datetime.fromtimestamp(int(milliseconds) / 1000, tz=UTC)


def _to_millis(moment: datetime) -> str:
    return str(int(ensure_utc(moment).timestamp() * 1000))


def _optional_float(value: Any) -> float | None:
    return float(value) if value not in (None, "") else None


def _inst_type(symbol: str) -> str:
    """由 OKX 的標的命名推斷類型：BTC-USDT-SWAP / BTC-USDT / BTC-USD-250328。"""
    parts = symbol.split("-")
    if parts[-1] == "SWAP":
        return "SWAP"
    return "SPOT" if len(parts) == 2 else "FUTURES"


def _parse_candle(row: list[str], *, is_spot: bool) -> Candle:
    """K 線欄位：[ts, o, h, l, c, vol, volCcy, volCcyQuote, confirm]。

    成交量欄位的意義依標的類型而不同（2026-12-26 實際呼叫確認）：
    - 合約：`vol` 是張數、`volCcy` 是 base asset 數量。
    - 現貨：`vol` 就是 base asset 數量、`volCcy` 是 quote 金額，沒有張數。
    """
    return Candle(
        open_time=_to_datetime(row[0]),
        open=float(row[1]),
        high=float(row[2]),
        low=float(row[3]),
        close=float(row[4]),
        volume=float(row[5] if is_spot else row[6]),
        volume_contracts=None if is_spot else float(row[5]),
        quote_volume=float(row[7]),
        is_closed=row[8] == "1",
        trade_count=None,
    )


def _parse_instrument(raw: dict[str, Any]) -> InstrumentSpec:
    base, quote = raw.get("baseCcy") or None, raw.get("quoteCcy") or None
    underlying = raw.get("uly") or raw.get("instFamily") or ""
    if (base is None or quote is None) and "-" in underlying:
        base, quote = underlying.split("-", 1)
    listed = raw.get("listTime")
    return InstrumentSpec(
        symbol=raw["instId"],
        market_type=_MARKET_TYPE_BY_INST_TYPE.get(raw["instType"], raw["instType"].lower()),
        base_asset=base,
        quote_asset=quote,
        settle_asset=raw.get("settleCcy") or None,
        contract_value=_optional_float(raw.get("ctVal")),
        contract_value_currency=raw.get("ctValCcy") or None,
        contract_multiplier=_optional_float(raw.get("ctMult")),
        tick_size=float(raw["tickSz"]),
        lot_size=float(raw["lotSz"]),
        min_order_size=float(raw["minSz"]),
        max_leverage=_optional_float(raw.get("lever")),
        listed_at=_to_datetime(listed) if listed else None,
        raw=dict(raw),
    )


def _parse_levels(rows: list[list[str]]) -> tuple[BookLevel, ...]:
    return tuple(BookLevel(price=float(row[0]), size=float(row[1])) for row in rows)


class OkxProvider:
    code = "okx"
    max_candles_per_request = MAX_CANDLES_PER_REQUEST

    def __init__(
        self,
        client: httpx.Client | None = None,
        *,
        retry: RetryPolicy | None = None,
        limiter: BlockingRateLimiter | None = None,
        stats_limiter: BlockingRateLimiter | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._client = client or httpx.Client(
            base_url=OKX_BASE_URL, timeout=REQUEST_TIMEOUT_SECONDS
        )
        self._retry = retry or RetryPolicy()
        self._sleep = sleep
        self._limiter = limiter or BlockingRateLimiter(
            DEFAULT_RATE_LIMIT_CALLS, DEFAULT_RATE_LIMIT_PERIOD_SECONDS
        )
        self._stats_limiter = stats_limiter or BlockingRateLimiter(
            STATS_RATE_LIMIT_CALLS, DEFAULT_RATE_LIMIT_PERIOD_SECONDS
        )

    def close(self) -> None:
        self._client.close()

    def capabilities(self) -> Mapping[DataCapability, CapabilityInfo]:
        return dict(_CAPABILITIES)

    # ---- K 線 ----
    def fetch_candles(
        self, symbol: str, timeframe: Timeframe, *, end: datetime | None, limit: int
    ) -> list[Candle]:
        params = {
            "instId": symbol,
            "bar": _BAR_BY_TIMEFRAME[timeframe],
            "limit": str(max(1, min(limit, MAX_CANDLES_PER_REQUEST))),
        }
        if end is not None:
            params["after"] = _to_millis(end)
        rows = self._get("/api/v5/market/history-candles", params)
        is_spot = _inst_type(symbol) == "SPOT"
        candles = self._parse(rows, lambda row: _parse_candle(row, is_spot=is_spot), "K 線")
        return sorted(candles, key=lambda candle: candle.open_time)

    # ---- 合約規格 ----
    def fetch_instrument(self, symbol: str) -> InstrumentSpec:
        params = {"instType": _inst_type(symbol), "instId": symbol}
        rows = self._get("/api/v5/public/instruments", params)
        if not rows:
            raise ProviderRequestError(f"OKX 沒有回傳 {symbol} 的合約規格")
        return self._parse(rows[:1], _parse_instrument, "合約規格")[0]

    # ---- 資金費率 ----
    def fetch_funding_rates(
        self, symbol: str, *, end: datetime | None, limit: int
    ) -> list[FundingRate]:
        params = {"instId": symbol, "limit": str(max(1, min(limit, MAX_FUNDING_PER_REQUEST)))}
        if end is not None:
            params["after"] = _to_millis(end)
        rows = self._get("/api/v5/public/funding-rate-history", params)
        rates = self._parse(
            rows,
            lambda row: FundingRate(
                funding_time=_to_datetime(row["fundingTime"]),
                funding_rate=float(row["fundingRate"]),
                realized_rate=_optional_float(row.get("realizedRate")),
            ),
            "資金費率",
        )
        return sorted(rates, key=lambda rate: rate.funding_time)

    # ---- 未平倉量 ----
    def fetch_open_interest(self, symbol: str) -> OpenInterestPoint:
        params = {"instType": _inst_type(symbol), "instId": symbol}
        rows = self._get("/api/v5/public/open-interest", params)
        if not rows:
            raise ProviderRequestError(f"OKX 沒有回傳 {symbol} 的未平倉量")
        return self._parse(
            rows[:1],
            lambda row: OpenInterestPoint(
                timestamp=_to_datetime(row["ts"]),
                open_interest=float(row["oi"]),
                open_interest_base=_optional_float(row.get("oiCcy")),
                open_interest_usd=_optional_float(row.get("oiUsd")),
            ),
            "未平倉量",
        )[0]

    def fetch_open_interest_history(
        self, symbol: str, timeframe: Timeframe, *, end: datetime | None, limit: int
    ) -> list[OpenInterestPoint]:
        """回傳時間早於 `end` 的最近 `limit` 筆未平倉量，由舊到新排序。"""
        period = _OI_PERIOD_BY_TIMEFRAME.get(timeframe)
        if period is None:
            raise UnsupportedDataError(f"OKX 不提供 {timeframe.value} 週期的未平倉量歷史")
        params = {
            "instId": symbol,
            "period": period,
            "limit": str(max(1, min(limit, MAX_OPEN_INTEREST_PER_REQUEST))),
        }
        if end is not None:
            params["end"] = _to_millis(end)
        rows = self._get(
            "/api/v5/rubik/stat/contracts/open-interest-history", params, self._stats_limiter
        )
        points = self._parse(
            rows,
            lambda row: OpenInterestPoint(
                timestamp=_to_datetime(row[0]),
                open_interest=float(row[1]),
                open_interest_base=_optional_float(row[2]),
                open_interest_usd=_optional_float(row[3]),
            ),
            "未平倉量歷史",
        )
        return sorted(points, key=lambda point: point.timestamp)

    # ---- 委託簿 / 報價 ----
    def fetch_order_book(self, symbol: str, depth: int) -> OrderBookSnapshot:
        params = {"instId": symbol, "sz": str(max(1, min(depth, MAX_ORDER_BOOK_DEPTH)))}
        rows = self._get("/api/v5/market/books", params)
        if not rows:
            raise ProviderRequestError(f"OKX 沒有回傳 {symbol} 的委託簿")
        return self._parse(
            rows[:1],
            lambda book: OrderBookSnapshot(
                timestamp=_to_datetime(book["ts"]),
                bids=_parse_levels(book["bids"]),
                asks=_parse_levels(book["asks"]),
            ),
            "委託簿",
        )[0]

    def fetch_ticker(self, symbol: str) -> Ticker:
        rows = self._get("/api/v5/market/ticker", {"instId": symbol})
        if not rows:
            raise ProviderRequestError(f"OKX 沒有回傳 {symbol} 的報價")
        return self._parse(
            rows[:1],
            lambda row: Ticker(
                timestamp=_to_datetime(row["ts"]),
                bid_price=float(row["bidPx"]),
                bid_size=float(row["bidSz"]),
                ask_price=float(row["askPx"]),
                ask_size=float(row["askSz"]),
                last_price=float(row["last"]),
            ),
            "報價",
        )[0]

    # ---- 尚未支援的資料：明確拒絕，不回傳假資料 ----
    def fetch_liquidations(self, symbol: str) -> None:
        raise UnsupportedDataError(_CAPABILITIES[DataCapability.LIQUIDATIONS].note)

    def fetch_long_short_ratio(self, symbol: str) -> None:
        raise UnsupportedDataError(_CAPABILITIES[DataCapability.LONG_SHORT_RATIO].note)

    # ---- 內部 ----
    @staticmethod
    def _parse(rows: list[Any], parser: Callable[[Any], Any], label: str) -> list[Any]:
        try:
            return [parser(row) for row in rows]
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise ProviderRequestError(f"無法解析 OKX 的{label}回應：{exc!r}") from exc

    def _get(
        self, path: str, params: dict[str, str], limiter: BlockingRateLimiter | None = None
    ) -> list[Any]:
        active_limiter = limiter or self._limiter

        def attempt() -> list[Any]:
            active_limiter.acquire()
            return self._request_once(path, params)

        try:
            return call_with_retry(
                attempt,
                self._retry,
                lambda exc: isinstance(exc, _TransientError),
                sleep=self._sleep,
            )
        except _TransientError as exc:
            raise ProviderUnavailableError(f"OKX {path} 重試後仍然失敗：{exc}") from exc

    def _request_once(self, path: str, params: dict[str, str]) -> list[Any]:
        try:
            response = self._client.get(path, params=params)
        except httpx.TransportError as exc:
            raise _TransientError(f"網路錯誤：{type(exc).__name__}") from exc

        if response.status_code == 429 or response.status_code >= 500:
            raise _TransientError(f"HTTP {response.status_code}")
        try:
            payload = response.json()
        except ValueError as exc:
            raise ProviderRequestError(f"OKX 回應不是 JSON（HTTP {response.status_code}）") from exc
        if not isinstance(payload, dict):
            raise ProviderRequestError(f"OKX 回應的格式不符（HTTP {response.status_code}）")

        code = str(payload.get("code", ""))
        if code in RETRYABLE_CODES:
            raise _TransientError(f"OKX code {code}：{payload.get('msg', '')}")
        if code != SUCCESS_CODE:
            raise ProviderRequestError(f"OKX code {code}：{payload.get('msg', '')}", code=code)
        data = payload.get("data")
        if not isinstance(data, list):
            raise ProviderRequestError("OKX 回應缺少 data 陣列")
        return data
