"""模擬交易的行情更新：把資料庫裡的 K 線與資金費率補到現在（資料來源是假的）。"""

from datetime import datetime, timedelta
from itertools import pairwise

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.timeframes import Timeframe
from app.models import FundingRateRecord, MarketCandle, TradingSymbol
from app.modules.market_data.errors import ProviderProtocolError, ProviderUnavailableError
from app.modules.market_data.types import Candle, FundingRate
from app.services import paper_feed
from app.services.paper_feed import feed_state, refresh_market_data
from tests.fixtures.paper_db import BTC, FEED_PAGES, M5, T0, ReplayFeed, at, seed_market

pytestmark = pytest.mark.integration

M15, H1 = Timeframe.M15, Timeframe.H1
TIMEFRAMES = (M5, M15, H1)


@pytest.fixture
def market(db_session: Session, settings: Settings) -> tuple[TradingSymbol, ReplayFeed]:
    symbols, feed = seed_market(db_session, settings)
    return symbols[0], feed


def refresh(
    session: Session,
    symbol: TradingSymbol,
    feed: ReplayFeed,
    now: datetime,
    pages: int = FEED_PAGES,
) -> paper_feed.FeedReport:
    feed.now = now
    return refresh_market_data(session, feed, [symbol], TIMEFRAMES, now=now, max_pages=pages)


def closed_count(session: Session, timeframe: Timeframe) -> int:
    stmt = select(func.count()).where(
        MarketCandle.timeframe == timeframe.value, MarketCandle.is_closed.is_(True)
    )
    return session.scalar(stmt) or 0


def funding_count(session: Session) -> int:
    return session.scalar(select(func.count()).select_from(FundingRateRecord)) or 0


def test_every_series_is_brought_up_to_now(
    db_session: Session, market: tuple[TradingSymbol, ReplayFeed]
) -> None:
    symbol, feed = market
    before = {timeframe: closed_count(db_session, timeframe) for timeframe in TIMEFRAMES}
    settlements = funding_count(db_session)

    report = refresh(db_session, symbol, feed, at(days=1))

    added = {tf: closed_count(db_session, tf) - before[tf] for tf in TIMEFRAMES}
    assert added == {M5: 288, M15: 96, H1: 24}
    assert funding_count(db_session) - settlements == 3
    assert report.is_caught_up is True
    (state,) = feed_state(db_session, [symbol], TIMEFRAMES)
    assert set(state.last_closed.values()) == {at(days=1)}
    assert state.funding_times[-1] == at(days=1)


def test_nothing_is_requested_when_no_new_candle_or_settlement_can_exist_yet(
    db_session: Session, market: tuple[TradingSymbol, ReplayFeed]
) -> None:
    symbol, feed = market

    report = refresh(db_session, symbol, feed, T0 + timedelta(minutes=4))

    assert feed.requests == []
    assert (report.requests, report.candles_written, report.funding_written) == (0, 0, 0)
    assert report.is_caught_up is True


def test_timeframe_with_no_history_is_left_for_the_regular_sync(
    db_session: Session, market: tuple[TradingSymbol, ReplayFeed]
) -> None:
    symbol, feed = market
    db_session.execute(delete(MarketCandle).where(MarketCandle.timeframe == H1.value))
    db_session.commit()

    refresh(db_session, symbol, feed, at(days=1))

    assert closed_count(db_session, H1) == 0
    assert (H1.value, BTC) not in feed.requests
    (state,) = feed_state(db_session, [symbol], TIMEFRAMES)
    assert state.last_closed[H1] is None


def test_catching_up_is_spread_over_several_rounds_when_far_behind(
    db_session: Session, market: tuple[TradingSymbol, ReplayFeed]
) -> None:
    symbol, feed = market

    first = refresh(db_session, symbol, feed, at(days=3), pages=2)
    reports = [refresh(db_session, symbol, feed, at(days=3), pages=2) for _ in range(5)]

    assert first.is_caught_up is False
    assert reports[-1].is_caught_up is True
    (state,) = feed_state(db_session, [symbol], TIMEFRAMES)
    assert set(state.last_closed.values()) == {at(days=3)}


def test_missed_settlements_are_fetched_page_by_page_until_they_join_what_is_stored(
    db_session: Session,
    market: tuple[TradingSymbol, ReplayFeed],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    symbol, feed = market
    monkeypatch.setattr(paper_feed, "FUNDING_PAGE_SIZE", 2)
    settlements = funding_count(db_session)

    refresh(db_session, symbol, feed, at(days=2))

    # 兩天有 6 次結算，一頁只有 2 筆：要往回翻到接上資料庫裡已經有的那一筆
    assert funding_count(db_session) - settlements == 6
    assert feed.requests.count(("funding", BTC)) >= 3
    times = db_session.scalars(
        select(FundingRateRecord.funding_time).order_by(FundingRateRecord.funding_time)
    ).all()
    gaps = {later - earlier for earlier, later in pairwise(times)}
    assert gaps == {timedelta(hours=8)}


def test_source_with_no_settlements_at_all_is_not_an_error(
    db_session: Session, market: tuple[TradingSymbol, ReplayFeed]
) -> None:
    class NoFunding(ReplayFeed):
        def fetch_funding_rates(
            self, symbol: str, *, end: datetime | None, limit: int
        ) -> list[FundingRate]:
            return []

    symbol, feed = market
    settlements = funding_count(db_session)

    report = refresh(db_session, symbol, NoFunding(feed.series), at(days=1))

    assert funding_count(db_session) == settlements
    assert report.funding_written == 0 and report.is_caught_up is True


def test_pagination_that_does_not_move_back_is_reported_instead_of_looping(
    db_session: Session,
    market: tuple[TradingSymbol, ReplayFeed],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Stuck(ReplayFeed):
        """不管游標在哪裡，永遠回傳最新的那一頁。"""

        def fetch_funding_rates(
            self, symbol: str, *, end: datetime | None, limit: int
        ) -> list[FundingRate]:
            return super().fetch_funding_rates(symbol, end=None, limit=limit)

    symbol, feed = market
    monkeypatch.setattr(paper_feed, "FUNDING_PAGE_SIZE", 2)

    with pytest.raises(ProviderProtocolError, match="游標沒有前進"):
        refresh(db_session, symbol, Stuck(feed.series), at(days=2))


@pytest.mark.parametrize("broken", [float("nan"), float("inf"), 5.0])
def test_settlement_the_source_gets_wrong_is_not_stored_and_neither_is_anything_after_it(
    db_session: Session, market: tuple[TradingSymbol, ReplayFeed], broken: float
) -> None:
    class Broken(ReplayFeed):
        """其中一次結算的費率不是有限的數值，或大到不合理。"""

        def fetch_funding_rates(
            self, symbol: str, *, end: datetime | None, limit: int
        ) -> list[FundingRate]:
            rates = super().fetch_funding_rates(symbol, end=end, limit=limit)
            return [
                FundingRate(r.funding_time, broken, None) if r.funding_time == at(hours=16) else r
                for r in rates
            ]

    symbol, feed = market
    settlements = funding_count(db_session)

    with pytest.raises(ProviderProtocolError, match="資金費率不合理"):
        refresh(db_session, symbol, Broken(feed.series), at(days=1))

    # 一天有 3 次結算，第 2 次是壞的：只存它之前的。存了它之後的，帳戶就會越過一次沒有紀錄的結算
    assert funding_count(db_session) - settlements == 1
    (state,) = feed_state(db_session, [symbol], TIMEFRAMES)
    assert state.funding_times[-1] == at(hours=8)


def stored_funding_times(session: Session) -> set[datetime]:
    return set(session.scalars(select(FundingRateRecord.funding_time)))


def test_funding_further_behind_than_one_round_can_fetch_is_not_stored_with_a_hole(
    db_session: Session,
    market: tuple[TradingSymbol, ReplayFeed],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 落後 3 天（9 次結算），一頁 3 筆、一次最多 2 頁：接不上資料庫裡最新的那一筆。
    # 資料來源是由新到舊給的——只存要到的那幾頁，中間就會留下之後不會再補的洞
    symbol, feed = market
    monkeypatch.setattr(paper_feed, "FUNDING_PAGE_SIZE", 3)
    before = stored_funding_times(db_session)

    cut = [refresh(db_session, symbol, feed, at(days=3, minutes=1), pages=2) for _ in range(2)]

    assert [(report.funding_written, report.is_caught_up) for report in cut] == [(0, False)] * 2
    assert stored_funding_times(db_session) == before

    enough = refresh(db_session, symbol, feed, at(days=3, minutes=1), pages=4)

    assert enough.funding_written == 9
    assert stored_funding_times(db_session) - before == {at(hours=8 * n) for n in range(1, 10)}


def test_funding_interrupted_between_pages_is_fetched_again_instead_of_leaving_a_hole(
    db_session: Session,
    market: tuple[TradingSymbol, ReplayFeed],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Flaky(ReplayFeed):
        """第 2 頁資金費率連線中斷一次。"""

        calls = 0

        def fetch_funding_rates(
            self, symbol: str, *, end: datetime | None, limit: int
        ) -> list[FundingRate]:
            self.calls += 1
            if self.calls == 2:
                raise ProviderUnavailableError("模擬連線中斷")
            return super().fetch_funding_rates(symbol, end=end, limit=limit)

    symbol, feed = market
    flaky = Flaky(feed.series)
    monkeypatch.setattr(paper_feed, "FUNDING_PAGE_SIZE", 3)
    before = stored_funding_times(db_session)

    with pytest.raises(ProviderUnavailableError):
        refresh(db_session, symbol, flaky, at(days=3, minutes=1))

    assert stored_funding_times(db_session) == before  # 第 1 頁（最新的 3 筆）沒有被存下來

    refresh(db_session, symbol, flaky, at(days=3, minutes=2))

    assert stored_funding_times(db_session) - before == {at(hours=8 * n) for n in range(1, 10)}


def test_candles_the_source_gets_wrong_are_dropped_and_the_rest_are_kept(
    db_session: Session, market: tuple[TradingSymbol, ReplayFeed]
) -> None:
    class Broken(ReplayFeed):
        """其中一根的最高價比最低價還低。"""

        def fetch_candles(
            self, symbol: str, timeframe: Timeframe, *, end: datetime | None, limit: int
        ) -> list[Candle]:
            candles = super().fetch_candles(symbol, timeframe, end=end, limit=limit)
            return [
                (
                    Candle(
                        c.open_time, c.open, c.low - 1, c.high + 1, c.close, c.volume, c.is_closed
                    )
                    if c.open_time == at(hours=2) and timeframe is M5
                    else c
                )
                for c in candles
            ]

    symbol, feed = market
    before = closed_count(db_session, M5)

    refresh(db_session, symbol, Broken(feed.series), at(hours=4))

    assert closed_count(db_session, M5) - before == 47  # 48 根裡少了壞掉的那一根
    missing = db_session.scalar(
        select(func.count()).where(
            MarketCandle.timeframe == M5.value, MarketCandle.open_time == at(hours=2)
        )
    )
    assert missing == 0
