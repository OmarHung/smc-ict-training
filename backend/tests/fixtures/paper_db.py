"""模擬交易（服務 + 資料庫 + API）測試共用的建構工具。

市場資料沿用資料集測試的那一份（固定種子的隨機走勢：5m / 15m / 1H，從 2026-03-02 起 12.5 天）。
資料庫一開始只有到 `T0`（第 6 天）為止的 K 線與資金費率；之後的行情放在假的資料來源
（`ReplayFeed`）手上，它只給得出「現在」以前的——測試把「現在」往後撥，就像時間在走。

`expected` 不經過資料庫、不經過行情更新，直接用同一段行情在記憶體裡算一次：
它是「帳戶裡應該有什麼」的對照。
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.timeframes import Timeframe
from app.models import (
    StrategyVersion,
    TradingAccount,
    TradingEquityPoint,
    TradingOrder,
    TradingPosition,
    TradingSignal,
    TradingSymbol,
    TradingTransaction,
)
from app.modules.backtesting.config import BacktestSpec
from app.modules.backtesting.signals import generate_signals
from app.modules.backtesting.simulator import (
    ModelFilter,
    SessionSimulation,
    SymbolMarket,
    simulate_session,
)
from app.modules.backtesting.types import Signal
from app.modules.market_data.errors import ProviderUnavailableError
from app.modules.market_data.provider import CapabilityInfo, DataCapability
from app.modules.market_data.types import Candle, FundingRate, InstrumentSpec
from app.modules.paper_trading.ledger import Ledger, build_ledger
from app.modules.paper_trading.strategy import session_spec
from app.modules.risk_management.contract import ContractSpec
from app.modules.smc.types import Bar
from app.repositories.market_data import find_symbol
from app.services.bootstrap import ensure_reference_data
from app.services.paper_sessions import create_account
from app.services.paper_tick import TickResult, TickSettings, tick_account
from tests.fixtures.analysis import PRICE_DECIMALS, store_bars
from tests.fixtures.backtest_db import (
    FUNDING_INTERVAL,
    FUNDING_RATE,
    MAX_BARS,
    give_contract,
    make_backtest_spec,
    store_funding,
)
from tests.fixtures.bars import BAR_START
from tests.fixtures.dataset_db import BTC, ETH, M5, five_minute_bars, series_of

SEEDS = {BTC: 11, ETH: 23}
T0 = BAR_START + timedelta(days=6)
"""資料庫一開始有到這一刻為止的行情。"""
DATA_END = BAR_START + timedelta(days=12, hours=12)
FEED_PAGES = 50
MAX_FAILURES = 30
Series = Mapping[Timeframe, Sequence[Bar]]


def at(days: float = 0, hours: float = 0, minutes: float = 0) -> datetime:
    """`T0` 之後的某一刻。"""
    return T0 + timedelta(days=days, hours=hours, minutes=minutes)


def contract_of(symbol: str) -> ContractSpec:
    """`give_contract` 給的合約規格（一張 0.01 單位標的）。"""
    return ContractSpec(symbol, 0.01, 0.01, 0.01, 0.01, 100.0)


def as_stored(series: Series) -> dict[Timeframe, list[Bar]]:
    """成交量取到小數兩位的同一份行情。

    15m / 1H 是由 5 分鐘 K 線合成的，成交量是幾個數字的總和，不一定剛好是兩位小數；
    資料庫以固定小數位數儲存，讀出來會差在最後一位。先取到兩位，對照才能逐位元比較。
    """
    return {
        timeframe: [replace(bar, volume=round(bar.volume, PRICE_DECIMALS)) for bar in bars]
        for timeframe, bars in series.items()
    }


def funding_times(until: datetime) -> list[datetime]:
    count = int((until - BAR_START) / FUNDING_INTERVAL) + 1
    return [BAR_START + FUNDING_INTERVAL * index for index in range(count)]


class ReplayFeed:
    """假的資料來源：手上有整段行情，但只給得出 `now` 以前的。

    正在形成的那一根 K 線也會給（標示為未收盤，價格停在開盤價）——它不可以被用到。
    """

    code = "replay"

    def __init__(self, series: Mapping[str, Series], *, page_size: int = 100) -> None:
        self.series = series
        self.max_candles_per_request = page_size
        self.now = T0
        self.is_down = False
        self.withheld: dict[Timeframe, datetime] = {}
        """這些時間框架只給得出在指定時刻以前收盤的 K 線（模擬某個序列晚到）。"""
        self.funding_until: datetime | None = None
        """只給得出這個時刻以前的資金費率（模擬結算紀錄晚到）；None 代表到 `now`。"""
        self.requests: list[tuple[str, str]] = []

    def capabilities(self) -> Mapping[DataCapability, CapabilityInfo]:
        return {capability: CapabilityInfo(True) for capability in DataCapability}

    def _record(self, kind: str, symbol: str) -> None:
        self.requests.append((kind, symbol))
        if self.is_down:
            raise ProviderUnavailableError("模擬連線中斷")

    def fetch_candles(
        self, symbol: str, timeframe: Timeframe, *, end: datetime | None, limit: int
    ) -> list[Candle]:
        self._record(timeframe.value, symbol)
        latest = min(self.now, self.withheld.get(timeframe, self.now))
        candles: list[Candle] = []
        for bar in self.series[symbol][timeframe]:
            if bar.open_time > latest or (end is not None and bar.open_time >= end):
                continue
            if bar.close_time <= latest:
                candles.append(
                    Candle(bar.open_time, bar.open, bar.high, bar.low, bar.close, bar.volume, True)
                )
            else:
                forming = (bar.open,) * 4
                candles.append(Candle(bar.open_time, *forming, bar.volume / 2, False))
        return candles[-limit:]

    def fetch_funding_rates(
        self, symbol: str, *, end: datetime | None, limit: int
    ) -> list[FundingRate]:
        self._record("funding", symbol)
        latest = self.now if self.funding_until is None else min(self.now, self.funding_until)
        rates = [
            FundingRate(moment, FUNDING_RATE, None)
            for moment in funding_times(latest)
            if end is None or moment < end
        ]
        return rates[-limit:]

    def fetch_instrument(self, symbol: str) -> InstrumentSpec:
        raise NotImplementedError("模擬交易不會重新同步合約規格")


def seed_market(
    session: Session,
    settings: Settings,
    symbols: Sequence[str] = (BTC,),
    *,
    until: datetime = T0,
) -> tuple[list[TradingSymbol], ReplayFeed]:
    """建立標的與合約規格，把到 `until` 為止的行情寫進資料庫；其餘的留在回傳的資料來源手上。"""
    ensure_reference_data(session, settings)
    found: list[TradingSymbol] = []
    series: dict[str, Series] = {}
    for name in symbols:
        symbol = find_symbol(session, settings.default_exchange, name)
        assert symbol is not None
        give_contract(session, symbol)
        series[name] = as_stored(series_of(five_minute_bars(SEEDS[name])))
        for timeframe, bars in series[name].items():
            known = [bar for bar in bars if bar.close_time <= until]
            store_bars(session, symbol.id, known, timeframe=timeframe)
        store_funding(session, symbol.id, count=len(funding_times(until)))
        found.append(symbol)
    session.commit()
    return found, ReplayFeed(series)


def start_session(
    session: Session,
    *,
    now: datetime = T0 + timedelta(minutes=2),
    spec: BacktestSpec | None = None,
    name: str = "paper-test",
    max_days: int = 30,
) -> TradingAccount:
    """建立一個模擬帳戶；預設在 `T0` 之後兩分鐘啟動（所以從 `T0 + 5 分鐘` 開始處理）。"""
    account = create_account(
        session,
        name=name,
        spec=spec or make_backtest_spec(),
        now=now,
        max_days=max_days,
        requested_by="tester",
    )
    session.commit()  # 處理帳戶的函式會自己管理交易：先把帳戶交出去
    return account


def tick(
    session: Session,
    account: TradingAccount,
    feed: ReplayFeed,
    now: datetime,
    **settings: Any,
) -> TickResult:
    """把「現在」撥到 `now`，對帳戶做一次處理。"""
    feed.now = now
    defaults = {
        "max_bars": MAX_BARS,
        "feed_max_pages": FEED_PAGES,
        "max_consecutive_failures": MAX_FAILURES,
    }
    used = TickSettings(**{**defaults, **settings})
    return tick_account(session, account.id, provider_for=lambda _: feed, settings=used, now=now)


def spec_of(session: Session, account: TradingAccount, end: datetime) -> BacktestSpec:
    version = session.get(StrategyVersion, account.strategy_version_id)
    assert version is not None
    return session_spec(version.spec, start=account.started_at, end=end)


def expected(
    session: Session,
    account: TradingAccount,
    feed: ReplayFeed,
    as_of: datetime,
    *,
    is_final: bool = False,
    scores: Callable[[Sequence[Signal]], ModelFilter] | None = None,
) -> tuple[SessionSimulation, Ledger]:
    """不經過資料庫的對照：直接用同一段行情（到 `as_of` 為止）算出帳戶應該有的內容。

    `scores`：策略有模型時，替偵測到的 Setup 評分的函式（對照不自己載入模型）。
    """
    spec = spec_of(session, account, as_of)
    warmed = {*spec.engine_timeframes, spec.regime.timeframe}
    settlements = tuple(
        (moment, FUNDING_RATE) for moment in funding_times(as_of) if moment >= spec.warmup_start
    )
    markets: dict[str, SymbolMarket] = {}
    signals, invalidations = [], []
    for name in spec.symbols:
        series = {
            timeframe: [
                bar
                for bar in bars
                if bar.close_time <= as_of
                and bar.open_time >= (spec.warmup_start if timeframe in warmed else spec.start)
            ]
            for timeframe, bars in feed.series[name].items()
            if timeframe in spec.data_timeframes
        }
        detected = generate_signals(
            name,
            {timeframe: bars for timeframe, bars in series.items() if timeframe in warmed},
            spec=spec,
            funding=settlements,
            includes_end=True,
        )
        signals.extend(detected.signals)
        invalidations.extend(detected.invalidations)
        markets[name] = SymbolMarket(
            contract_of(name), series[spec.execution.timeframe], settlements
        )
    simulation = simulate_session(
        spec,
        markets,
        signals,
        invalidations,
        model_filter=scores(signals) if scores else None,
        is_final=is_final,
    )
    contracts = {name: contract_of(name) for name in spec.symbols}
    return simulation, build_ledger(simulation, spec, contracts)


def stored_rows(
    session: Session, model: type[Any], account: TradingAccount, order_by: str
) -> list[dict[str, Any]]:
    """帳戶在某一張表裡的所有列（不含資料庫自己的 id 與帳戶 id），依 `order_by` 排序。"""
    table = model.__table__
    columns = [column for column in table.columns if column.name not in ("id", "account_id")]
    ordering = [table.columns[order_by]]
    if "setup_id" in table.columns:
        ordering.append(table.columns["setup_id"])
    stmt = select(*columns).where(model.account_id == account.id).order_by(*ordering)
    return [dict(row._mapping) for row in session.execute(stmt)]


TABLES: dict[str, tuple[type[Any], str]] = {
    "signals": (TradingSignal, "detected_at"),
    "orders": (TradingOrder, "submitted_at"),
    "positions": (TradingPosition, "entry_time"),
    "transactions": (TradingTransaction, "sequence"),
    "equity": (TradingEquityPoint, "time"),
}


def stored(session: Session, account: TradingAccount) -> dict[str, list[dict[str, Any]]]:
    """帳戶在資料庫裡的全部內容（每一張表）。"""
    return {
        name: stored_rows(session, model, account, order_by)
        for name, (model, order_by) in TABLES.items()
    }


def in_ledger_order(rows: list[dict[str, Any]], key: str) -> list[dict[str, Any]]:
    return sorted(rows, key=lambda row: (row[key], row.get("setup_id", "")))


def difference(found: list[dict[str, Any]], wanted: list[dict[str, Any]]) -> str | None:
    """兩份列表第一個不一樣的地方（哪一列的哪一欄）；完全一樣時是 None。"""
    if len(found) != len(wanted):
        return f"列數不同：資料庫 {len(found)} 列，帳本 {len(wanted)} 列"
    for index, (have, want) in enumerate(zip(found, wanted, strict=True)):
        for key in sorted({*have, *want}):
            if have.get(key) != want.get(key):
                return f"第 {index} 列的 {key}：{_inside(have.get(key), want.get(key))}"
    return None


def _inside(have: Any, want: Any) -> str:
    """兩個值哪裡不一樣；都是物件時只列出不一樣的鍵。"""
    if isinstance(have, dict) and isinstance(want, dict):
        keys = sorted(key for key in {*have, *want} if have.get(key) != want.get(key))
        return "；".join(f"{key} 資料庫 {have.get(key)!r}，帳本 {want.get(key)!r}" for key in keys)
    return f"資料庫 {have!r}，帳本 {want!r}"


def assert_matches(found: dict[str, list[dict[str, Any]]], ledger: Ledger) -> None:
    """資料庫裡的內容與帳本一致（逐列、逐欄）。"""
    wanted = {
        "signals": in_ledger_order(list(ledger.signals), "detected_at"),
        "orders": in_ledger_order(list(ledger.orders), "submitted_at"),
        "positions": in_ledger_order(list(ledger.positions), "entry_time"),
        "transactions": list(ledger.transactions),
        "equity": list(ledger.equity),
    }
    problems = {name: difference(found[name], rows) for name, rows in wanted.items()}
    assert {name: problem for name, problem in problems.items() if problem} == {}


def with_gap(feed: ReplayFeed, symbol: str, opens_at: datetime, price: float) -> ReplayFeed:
    """同一份行情，但在 `opens_at` 開盤的那一根 5 分鐘 K 線直接跳空到 `price`。

    隨機走勢的每一根都從上一根的收盤價開盤，沒有跳空；要看「虧損超過全部資金」只能自己放一根。
    """
    gap = Bar(
        opens_at,
        opens_at + M5.delta,
        price,
        round(price * 1.01, 2),
        round(price * 0.99, 2),
        price,
        1.0,
    )
    bars = [gap if bar.open_time == opens_at else bar for bar in feed.series[symbol][M5]]
    assert gap in bars, "找不到要換掉的那一根 K 線"
    series = {**feed.series, symbol: {**feed.series[symbol], M5: bars}}
    return ReplayFeed(series, page_size=feed.max_candles_per_request)


__all__ = [
    "BTC",
    "DATA_END",
    "ETH",
    "M5",
    "T0",
    "ReplayFeed",
    "assert_matches",
    "at",
    "contract_of",
    "expected",
    "funding_times",
    "seed_market",
    "spec_of",
    "start_session",
    "stored",
    "stored_rows",
    "tick",
    "with_gap",
]
