"""用沒看過的早期歷史檢查固定的模型。標準：docs/concepts/PATTERN_NET_HISTORY.md。"""

from collections.abc import Sequence
from dataclasses import dataclass, fields
from datetime import UTC, datetime
from enum import StrEnum

import numpy as np

from app.modules.pattern_net import spec as net_spec
from app.modules.pattern_net_trade.evaluation import Report
from app.modules.pattern_net_trade.signals import (
    HORIZON_SECONDS,
    Signals,
    leave_if_done,
    signals_from,
)
from app.modules.pattern_net_trade.spec import TIMEFRAME
from app.modules.pattern_net_trade.trades import Candles, Fills
from app.modules.smc.types import Bar

VERSION = "1.0.0"
LIMIT = datetime(2018, 3, 1, tzinfo=UTC)
"""封存資料從這一天開始：之後的行情一律不下載、不讀取。"""
MIN_PARTS = 8
"""合成一根 4H 至少要有幾根 15 分鐘 K 線（完整是 16 根）。"""
MAX_SPAN_BARS = 134
"""型態之前的 128 根 4H 最多可以跨幾根的時間。"""
SIGNIFICANCE = 0.05
MIN_TRADES = 50


@dataclass(frozen=True, slots=True)
class Source:
    symbol: str
    warmup: datetime
    start: datetime


SOURCES = (
    Source("tBTCUSD", datetime(2014, 12, 1, tzinfo=UTC), datetime(2015, 1, 1, tzinfo=UTC)),
    Source("tETHUSD", datetime(2016, 12, 1, tzinfo=UTC), datetime(2017, 1, 1, tzinfo=UTC)),
)


class Verdict(StrEnum):
    SEPARATES = "separates"
    DOES_NOT_SEPARATE = "does_not_separate"
    INSUFFICIENT = "insufficient"


def combine_traded(base: Sequence[Bar]) -> list[Bar]:
    """由實際有成交的 K 線合成 4H；太少的那一段不產生 K 線，不補資料。"""
    groups: dict[datetime, list[Bar]] = {}
    for bar in base:
        groups.setdefault(TIMEFRAME.floor(bar.open_time), []).append(bar)
    return [
        Bar(
            open_time=opened,
            close_time=opened + TIMEFRAME.delta,
            open=group[0].open,
            high=max(bar.high for bar in group),
            low=min(bar.low for bar in group),
            close=group[-1].close,
            volume=sum(bar.volume for bar in group),
        )
        for opened, group in groups.items()
        if len(group) >= MIN_PARTS
    ]


def find_history(
    base: Sequence[Bar], start: datetime, window: int = net_spec.NET.window
) -> tuple[Signals, Fills]:
    """一個商品的型態與交易。型態不使用大週期趨勢，所以不需要日線。"""
    if base[-1].close_time > LIMIT:
        raise ValueError("資料超過 2018-03-01，那是封存資料的期間，不能使用")
    bars = combine_traded(base)
    # 收盤剛好在期限前 48 根的型態仍有完整期限，所以上限多一秒
    until = base[-1].close_time.timestamp() - HORIZON_SECONDS + 1
    found = signals_from(bars, lambda _: None, start.timestamp(), until, window)
    closes = np.array([bar.close_time.timestamp() for bar in bars])
    index = np.searchsorted(closes, found.opened_at)
    span = (found.opened_at - closes[index - window + 1]) / TIMEFRAME.delta.total_seconds() + 1
    keep = span <= MAX_SPAN_BARS
    found = Signals(**{item.name: getattr(found, item.name)[keep] for item in fields(found)})
    return found, _trade(found, Candles.from_bars(base))


def _trade(found: Signals, candles: Candles) -> Fills:
    left = []
    for moment, entry, side, unit in zip(
        found.opened_at, found.entry, found.side, found.unit, strict=True
    ):
        result = leave_if_done(candles, float(moment), float(entry), int(side), float(unit))
        if result is None:
            raise ValueError("交易還沒有結束，不應該出現在這裡")
        left.append(result)
    return Fills(
        side=found.side,
        unit=found.unit,
        entry=found.entry,
        exit=np.array([price for _, price, _ in left], dtype=np.float64),
        reason=np.array([int(reason) for reason, _, _ in left], dtype=np.int64),
        opened_at=found.opened_at,
        closed_at=np.array([moment for _, _, moment in left], dtype=np.float64),
    )


def judge(report: Report) -> Verdict:
    high = report.high.count if report.high else 0
    if min(high, report.count - high) < MIN_TRADES:
        return Verdict.INSUFFICIENT
    gap = report.high_minus_low
    if gap is not None and gap.value > 0 and gap.p_value < SIGNIFICANCE:
        return Verdict.SEPARATES
    return Verdict.DOES_NOT_SEPARATE
