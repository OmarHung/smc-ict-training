"""模擬交易的資料洩漏（look-ahead）防護：帳戶在任何時刻的內容，都只能取決於那一刻之前的資料。

整條路一起檢查（行情更新 → 資料庫 → 規則引擎 → 決策與風險 → 撮合 → 寫入）：

- 資料庫裡已經有「現在」之後的行情時，它不會被用到。
- 還沒收盤的 K 線不會被用到——即使資料來源把它標示成已經收盤。
- 還沒到結算時間的資金費率不會被存下來。
- 之後的行情不論怎麼走，已經記錄的訊號、成交、權益與已經出場的交易都不會改變。
- 帳戶開始之前的行情只用來暖機：不會有任何訊號、進場單或成交發生在開始之前。

輸入是固定種子的隨機走勢，檢查的是不論走勢長什麼樣都必須成立的性質。
"""

from datetime import datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.timeframes import Timeframe
from app.models import FundingRateRecord, MarketCandle, TradingAccount
from app.modules.market_data.types import Candle, FundingRate
from app.services.paper_tick import TickOutcome
from tests.fixtures.backtest_db import FUNDING_RATE
from tests.fixtures.dataset_db import five_minute_bars, series_of
from tests.fixtures.paper_db import (
    BTC,
    DATA_END,
    M5,
    SEEDS,
    T0,
    ReplayFeed,
    as_stored,
    assert_matches,
    at,
    expected,
    seed_market,
    start_session,
    stored,
    tick,
)

pytestmark = [pytest.mark.leakage, pytest.mark.integration]

CUT = at(days=2)
END = at(days=5)
OTHER_SEED = 23
WILD_PRICE = 1_000.0


@pytest.fixture
def feed(db_session: Session, settings: Settings) -> ReplayFeed:
    return seed_market(db_session, settings)[1]


def history(found: dict[str, list[dict[str, Any]]], cut: datetime) -> dict[str, Any]:
    """帳本裡到 `cut` 為止已經成為歷史的部分。"""
    return {
        "signals": [row for row in found["signals"] if row["detected_at"] <= cut],
        "transactions": [row for row in found["transactions"] if row["time"] <= cut],
        "equity": [row for row in found["equity"] if row["time"] <= cut],
        "closed_trades": [
            row for row in found["positions"] if row["exit_time"] and row["exit_time"] <= cut
        ],
        "closed_orders": [
            row for row in found["orders"] if row["closed_at"] and row["closed_at"] <= cut
        ],
    }


def another_future(feed: ReplayFeed, cut: datetime) -> ReplayFeed:
    """到 `cut` 為止完全相同、之後走另一條路的行情。"""
    before = [bar for bar in five_minute_bars(SEEDS[BTC]) if bar.open_time < cut]
    after = [bar for bar in five_minute_bars(OTHER_SEED) if bar.open_time >= cut]
    return ReplayFeed({BTC: as_stored(series_of((*before, *after)))})


class EagerFeed(ReplayFeed):
    """把正在形成的 K 線標示成已經收盤、價格還離譜的資料來源。"""

    def fetch_candles(
        self, symbol: str, timeframe: Timeframe, *, end: datetime | None, limit: int
    ) -> list[Candle]:
        candles = super().fetch_candles(symbol, timeframe, end=end, limit=limit)
        return [
            candle if candle.is_closed else Candle(candle.open_time, *(WILD_PRICE,) * 4, 1.0, True)
            for candle in candles
        ]


class EarlyFundingFeed(ReplayFeed):
    """把下一次（還沒到結算時間）的資金費率也一起給出來的資料來源。"""

    def fetch_funding_rates(
        self, symbol: str, *, end: datetime | None, limit: int
    ) -> list[FundingRate]:
        rates = super().fetch_funding_rates(symbol, end=end, limit=limit)
        upcoming = rates[-1].funding_time + timedelta(hours=8)
        if end is None or upcoming < end:
            rates = [*rates, FundingRate(upcoming, FUNDING_RATE * 50, None)]
        return rates[-limit:]


def test_market_data_after_now_is_ignored_even_when_it_is_already_stored(
    db_session: Session, settings: Settings
) -> None:
    # 資料庫裡已經有整段行情（例如事後回補的歷史），「現在」只到第 2 天
    _, feed = seed_market(db_session, settings, until=DATA_END)
    account = start_session(db_session)

    result = tick(db_session, account, feed, CUT)

    assert (result.outcome, result.as_of) == (TickOutcome.ADVANCED, CUT)
    found = stored(db_session, account)
    assert_matches(found, expected(db_session, account, feed, CUT)[1])
    assert max(row["time"] for row in found["equity"]) == CUT
    assert max(row["detected_at"] for row in found["signals"]) <= CUT
    assert feed.requests == [], "資料庫裡的行情比現在還新：不需要向資料來源要任何東西"


def test_candle_that_has_not_closed_is_not_trusted_even_when_the_source_says_it_has(
    db_session: Session, feed: ReplayFeed
) -> None:
    eager = EagerFeed(feed.series)
    account = start_session(db_session)

    result = tick(db_session, account, eager, CUT + timedelta(minutes=3))

    assert result.as_of == CUT
    forming = db_session.scalars(
        select(MarketCandle).where(
            MarketCandle.timeframe == M5.value, MarketCandle.open_time == CUT
        )
    ).one()
    assert forming.is_closed is False
    assert_matches(stored(db_session, account), expected(db_session, account, feed, CUT)[1])
    # 真的收盤之後，離譜的那個版本被收盤的價格取代，帳戶用的是收盤的價格
    tick(db_session, account, feed, CUT + timedelta(minutes=5))
    db_session.refresh(forming)
    assert forming.is_closed is True and forming.close != WILD_PRICE
    later = expected(db_session, account, feed, CUT + timedelta(minutes=5))[1]
    assert_matches(stored(db_session, account), later)


def test_funding_rate_that_has_not_settled_yet_is_not_stored(
    db_session: Session, feed: ReplayFeed
) -> None:
    early = EarlyFundingFeed(feed.series)
    account = start_session(db_session)

    tick(db_session, account, early, at(hours=17))

    latest = db_session.scalars(
        select(FundingRateRecord.funding_time).order_by(FundingRateRecord.funding_time.desc())
    ).first()
    assert latest == at(hours=16)
    assert_matches(
        stored(db_session, account), expected(db_session, account, feed, at(hours=17))[1]
    )


@pytest.mark.parametrize("future", ["same", "different"])
def test_recorded_history_does_not_depend_on_what_happens_later(
    db_session: Session, feed: ReplayFeed, future: str
) -> None:
    account = start_session(db_session)
    tick(db_session, account, feed, CUT)
    recorded = history(stored(db_session, account), CUT)
    later_feed = feed if future == "same" else another_future(feed, CUT)

    for moment in (CUT + timedelta(hours=9), at(days=3, hours=14), END):
        assert tick(db_session, account, later_feed, moment).outcome is TickOutcome.ADVANCED

    found = stored(db_session, account)
    assert len(recorded["signals"]) > 10 and recorded["closed_trades"]
    assert history(found, CUT) == recorded
    assert len(found["signals"]) > len(recorded["signals"])
    assert_matches(found, expected(db_session, account, later_feed, END)[1])


def test_two_futures_really_are_different(db_session: Session, feed: ReplayFeed) -> None:
    other = another_future(feed, CUT)
    account = start_session(db_session)

    original = expected(db_session, account, feed, END)[1]
    changed = expected(db_session, account, other, END)[1]

    assert original.checksum(until=CUT) == changed.checksum(until=CUT)
    assert original.checksum() != changed.checksum()


def test_nothing_happens_before_the_session_starts(db_session: Session, feed: ReplayFeed) -> None:
    account = start_session(db_session)

    tick(db_session, account, feed, END)

    started = db_session.get_one(TradingAccount, account.id).started_at
    found = stored(db_session, account)
    assert started == T0 + timedelta(minutes=5)
    # 開始之前的行情（暖機用）裡成立的 Setup 不會出現，也不會被交易
    assert min(row["detected_at"] for row in found["signals"]) >= started
    assert min(row["submitted_at"] for row in found["orders"]) >= started
    assert min(row["entry_time"] for row in found["positions"]) > started
    assert min(row["time"] for row in found["transactions"]) > started
    assert min(row["time"] for row in found["equity"]) > started
