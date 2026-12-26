"""模擬交易的行情更新：把資料庫裡的 K 線與資金費率補到現在。

模擬交易需要的只是「把最新的幾根補進來」，所以這裡不建立同步工作紀錄（`data_sync_jobs`），
直接沿用同步流程的同一套做法：

- **只向資料來源讀取公開的市場資料**——這個系統沒有任何下單或讀取帳戶的程式碼。
- K 線由舊到新一段一段補，進度永遠連續；每一段寫完就 commit。
- 資金費率的資料來源是由新到舊分頁的：把頁收齊、確認接上資料庫裡最新的那一筆之後才一次寫入。
  只寫要到的那幾頁，中間就會留下之後不會再補的洞（帳戶會越過沒有紀錄的結算）。
- 不合理的資金費率（不是有限的數值、大到不可能）不存，它之後的也不存：帳戶停在那一次結算之前。
- 收盤時間還沒到的 K 線一律視為未收盤，即使資料來源標示為已收盤；不合理的 K 線會被剔除。
- 已經收盤的 K 線、已經存下來的資金費率都不會被覆寫（它們是不可變的歷史事實）。
- 沒有新的 K 線應該出現時（下一根還沒到收盤時間）不發出任何請求。

資料庫裡完全沒有資料的時間框架不會在這裡補：那需要先執行一般的市場資料同步（回補歷史）。
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.orm import Session

from app.core.timeframes import Timeframe
from app.models import TradingSymbol
from app.modules.market_data.backfill import iter_candle_pages_forward
from app.modules.market_data.errors import ProviderProtocolError
from app.modules.market_data.provider import MarketDataProvider
from app.modules.market_data.types import FundingRate
from app.modules.market_data.validation import (
    confirm_closed,
    normalize_candles,
    usable_funding_rates,
)
from app.modules.paper_trading.horizon import RECENT_SETTLEMENTS, SymbolFeed, next_settlement
from app.repositories.market_data import (
    latest_candle_open_time,
    oldest_unclosed_open_time,
    upsert_candles,
    upsert_funding_rates,
)
from app.repositories.trading import last_closed_candle_close, recent_funding_times

logger = logging.getLogger(__name__)

FUNDING_PAGE_SIZE = 100


@dataclass(frozen=True, slots=True)
class FeedReport:
    requests: int
    """向資料來源要了幾段 K 線、幾頁資金費率。"""
    candles_written: int
    funding_written: int
    is_caught_up: bool
    """False：落後太多，這一次只補了一部分（每個序列有段數上限），下一次繼續。"""


def _refresh_candles(
    session: Session,
    provider: MarketDataProvider,
    symbol: TradingSymbol,
    timeframe: Timeframe,
    now: datetime,
    max_pages: int,
) -> tuple[int, int, bool]:
    """補一個商品、一個時間框架的 K 線；回傳（請求的段數, 寫入的根數, 是否補到現在）。"""
    latest = latest_candle_open_time(session, symbol.id, timeframe, closed_only=True)
    if latest is None:
        return 0, 0, True  # 完全沒有資料：不是這裡補得了的
    if latest + 2 * timeframe.delta > now:
        return 0, 0, True  # 下一根還沒到收盤時間
    # 從最後一根已收盤的重新確認起；更早之前還有沒確認到的 K 線，就從那一根開始
    unclosed = oldest_unclosed_open_time(session, symbol.id, timeframe)
    start = latest if unclosed is None else min(latest, unclosed)
    pages = written = 0
    for page, _ in iter_candle_pages_forward(provider, symbol.symbol, timeframe, start, now):
        if pages >= max_pages:
            return pages, written, False
        pages += 1
        confirmed = [confirm_closed(candle, timeframe, now) for candle in page]
        normalized = normalize_candles(confirmed, timeframe)
        if normalized.issues:
            logger.warning(
                "行情更新剔除了 %d 根不合理的 K 線 symbol=%s tf=%s",
                len({issue.open_time for issue in normalized.issues}),
                symbol.symbol,
                timeframe.value,
            )
        counts = upsert_candles(
            session, symbol.id, timeframe, normalized.candles, source=provider.code
        )
        written += counts.inserted + counts.updated
        session.commit()  # 每一段 commit：中斷之後下一次從已經有的地方繼續
    return pages, written, True


def _fetch_new_funding(
    provider: MarketDataProvider, symbol: str, newest: datetime | None, max_pages: int
) -> tuple[list[FundingRate], int, bool]:
    """向資料來源要資金費率，由新到舊一頁一頁往回，直到接上 `newest`（資料庫裡最新的那一筆）。

    回傳（要到的紀錄, 請求的頁數, 有沒有接上）。資料來源沒有更舊的紀錄也算接上；
    資料庫裡完全沒有資料時只要最新的一頁。
    """
    collected: list[FundingRate] = []
    cursor: datetime | None = None
    for pages in range(1, max_pages + 1):
        page = provider.fetch_funding_rates(symbol, end=cursor, limit=FUNDING_PAGE_SIZE)
        if not page:
            return collected, pages, True
        oldest = page[0].funding_time
        if cursor is not None and oldest >= cursor:
            raise ProviderProtocolError("資金費率的分頁游標沒有前進")
        collected.extend(page)
        if newest is None or oldest <= newest:
            return collected, pages, True
        cursor = oldest
    return collected, max_pages, False


def _usable_prefix(rates: Sequence[FundingRate]) -> tuple[list[FundingRate], datetime | None]:
    """第一筆不合理的費率之前的那一段；回傳（那一段, 第一筆不合理的結算時刻——沒有就是 None）。"""
    usable, rejected = usable_funding_rates(rates)
    if not rejected:
        return usable, None
    usable_times = {rate.funding_time for rate in usable}
    first_bad = min(rate.funding_time for rate in rates if rate.funding_time not in usable_times)
    return [rate for rate in usable if rate.funding_time < first_bad], first_bad


def _refresh_funding(
    session: Session,
    provider: MarketDataProvider,
    symbol: TradingSymbol,
    now: datetime,
    max_pages: int,
) -> tuple[int, int, bool]:
    """補一個商品的資金費率；回傳（請求的頁數, 寫入的筆數, 是否補到現在）。

    依最近幾次的結算間隔推算下一次結算的時刻，還沒到就不發出請求。
    寫入的一定是緊接在資料庫最新一筆之後、連續的一段：接不上（落後超過這一次能要的頁數）
    就什麼都不寫；遇到不合理的費率就只寫到它之前，並丟出 `ProviderProtocolError`。
    """
    known = recent_funding_times(session, symbol.id, RECENT_SETTLEMENTS)
    due = next_settlement(known)
    if due is not None and due > now:
        return 0, 0, True
    newest = known[-1] if known else None
    fetched, pages, is_connected = _fetch_new_funding(provider, symbol.symbol, newest, max_pages)
    if not is_connected:
        logger.warning(
            "資金費率落後超過一次能補的範圍，這一次沒有寫入 symbol=%s pages=%d（請先同步市場資料）",
            symbol.symbol,
            pages,
        )
        return pages, 0, False
    # 還沒結算的不存（資料來源不應該給，這裡再擋一次）；已經存下來的不覆寫
    fresh = sorted(
        {
            rate.funding_time: rate
            for rate in fetched
            if rate.funding_time <= now and (newest is None or rate.funding_time > newest)
        }.values(),
        key=lambda rate: rate.funding_time,
    )
    usable, first_bad = _usable_prefix(fresh)
    written = upsert_funding_rates(session, symbol.id, usable, source=provider.code)
    session.commit()
    if first_bad is not None:
        raise ProviderProtocolError(
            f"{symbol.symbol} 在 {first_bad.isoformat()} 結算的資金費率不合理"
            "（不是有限的數值，或大到不可能），沒有存下來"
        )
    return pages, written, True


def refresh_market_data(
    session: Session,
    provider: MarketDataProvider,
    symbols: Sequence[TradingSymbol],
    timeframes: Sequence[Timeframe],
    *,
    now: datetime,
    max_pages: int,
) -> FeedReport:
    """把這些商品、這些時間框架的 K 線，以及資金費率補到 `now`。

    `max_pages`：每個序列這一次最多補幾段；落後太多時分幾次補完。
    資料來源的錯誤（`MarketDataError`）直接往上拋；已經 commit 的部分會保留。
    """
    requests = candles = funding = 0
    is_caught_up = True
    for symbol in symbols:
        for timeframe in timeframes:
            pages, written, done = _refresh_candles(
                session, provider, symbol, timeframe, now, max_pages
            )
            requests, candles = requests + pages, candles + written
            is_caught_up = is_caught_up and done
        pages, written, done = _refresh_funding(session, provider, symbol, now, max_pages)
        requests, funding = requests + pages, funding + written
        is_caught_up = is_caught_up and done
    return FeedReport(requests, candles, funding, is_caught_up)


def feed_state(
    session: Session, symbols: Sequence[TradingSymbol], timeframes: Sequence[Timeframe]
) -> list[SymbolFeed]:
    """資料庫裡每個商品的資料到哪裡了（算「可以處理到哪一刻」用）。"""
    return [
        SymbolFeed(
            symbol=symbol.symbol,
            last_closed={
                timeframe: last_closed_candle_close(session, symbol.id, timeframe)
                for timeframe in timeframes
            },
            funding_times=tuple(recent_funding_times(session, symbol.id, RECENT_SETTLEMENTS)),
        )
        for symbol in symbols
    ]
