"""模擬交易可以處理到哪一個時刻。

模擬交易每次都從開始的那一刻重算到「資料完整」的最後一刻（見 `PAPER_TRADING.md`）。
完整的意思是：那一刻以前收盤的每一根 K 線、那一刻以前結算的每一次資金費率，資料庫裡都已經有了。
這樣之後再重算時，已經處理過的這一段不會因為晚到的資料而改變。

K 線：某個時間框架最後一根已收盤的 K 線在 L 收盤，下一根要到 L + 一根的長度才收盤，
所以在那之前的任何時刻，這個時間框架的資料都是完整的。
資金費率：依最近幾次結算的最短間隔推算下一次結算的時刻；那一筆還沒進資料庫之前，不越過那個時刻。
策略不計入資金費率時也一樣要等：Setup 成立當下的資金費率是特徵之一。
交易所臨時把結算間隔改短時推算會落空（已知限制；發生時重算會發現歷史不一致，見 `ledger.py`）。
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import pairwise

from app.core.timeframes import Timeframe, ensure_utc

INSTANT = timedelta(microseconds=1)
RECENT_SETTLEMENTS = 6
"""推算結算間隔時看最近幾次結算。"""
TIME_FORMAT = "%Y-%m-%d %H:%M UTC"


@dataclass(frozen=True, slots=True)
class SymbolFeed:
    """一個商品目前在資料庫裡的資料到哪裡。"""

    symbol: str
    last_closed: Mapping[Timeframe, datetime | None]
    """每個需要的時間框架最後一根已收盤 K 線的**收盤**時間；完全沒有資料時是 None。"""
    funding_times: Sequence[datetime] = ()
    """最近幾次資金費率的結算時間，由舊到新。"""


@dataclass(frozen=True, slots=True)
class Horizon:
    as_of: datetime | None
    """可以處理到的時刻（撮合 K 線的收盤時間）；有時間框架完全沒有資料時是 None。"""
    waiting_for: str | None
    """已經該有、但還沒進資料庫的資料——它擋住了更晚的時刻。沒有在等任何東西時是 None。"""


@dataclass(frozen=True, slots=True)
class _Limit:
    moment: datetime
    """這份資料還完整的最後一個時刻。"""
    due: datetime
    """下一筆資料預計出現的時刻。"""
    waiting_for: str


def _describe(moment: datetime) -> str:
    return ensure_utc(moment).strftime(TIME_FORMAT)


def next_settlement(funding_times: Sequence[datetime]) -> datetime | None:
    """依最近幾次結算的最短間隔推算下一次結算的時刻；不到兩筆時無從推算，回傳 None。"""
    recent = sorted(funding_times)[-RECENT_SETTLEMENTS:]
    gaps = [later - earlier for earlier, later in pairwise(recent)]
    positive = [gap for gap in gaps if gap > timedelta(0)]
    return recent[-1] + min(positive) if positive else None


def _limits(feed: SymbolFeed, execution: Timeframe) -> list[_Limit] | str:
    """這個商品的每一份資料各自完整到哪裡；有時間框架完全沒有資料時回傳說明。"""
    if execution not in feed.last_closed:
        raise ValueError(f"{feed.symbol} 的資料缺少撮合用的時間框架 {execution.value}")
    limits: list[_Limit] = []
    for timeframe in sorted(feed.last_closed, key=lambda item: item.seconds):
        last = feed.last_closed[timeframe]
        if last is None:
            return f"{feed.symbol} {timeframe.value} 沒有任何已收盤的 K 線"
        due = ensure_utc(last) + timeframe.delta
        waiting = f"等待 {feed.symbol} {timeframe.value} 在 {_describe(due)} 收盤的 K 線"
        limits.append(_Limit(execution.floor(due - INSTANT), due, waiting))
    due_funding = next_settlement(feed.funding_times)
    if due_funding is not None:
        waiting = f"等待 {feed.symbol} 在 {_describe(due_funding)} 結算的資金費率"
        limits.append(_Limit(execution.floor(due_funding - INSTANT), due_funding, waiting))
    return limits


def data_horizon(feeds: Sequence[SymbolFeed], execution: Timeframe, *, now: datetime) -> Horizon:
    """所有商品的資料都完整的最後一個時刻，以及（落後時）正在等哪一份資料。

    `execution`：撮合用的時間框架；回傳的時刻一定是它的 K 線收盤時間，而且不晚於 `now`。
    """
    if not feeds:
        raise ValueError("至少要有一個商品")
    limits: list[_Limit] = []
    for feed in feeds:
        found = _limits(feed, execution)
        if isinstance(found, str):
            return Horizon(None, found)
        limits.extend(found)
    binding = min(limits, key=lambda limit: limit.moment)
    latest_possible = execution.floor(now)
    is_waiting = binding.due <= ensure_utc(now) and binding.moment < latest_possible
    return Horizon(
        min(binding.moment, latest_possible), binding.waiting_for if is_waiting else None
    )
