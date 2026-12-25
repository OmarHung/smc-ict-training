"""由 K 線直接算出的價格行為指標。輸入都是「到此刻為止已收盤」的 K 線（由舊到新）。

資料不夠時回傳 None，不用較少的資料湊數。
"""

import math
from collections.abc import Sequence
from itertools import pairwise

from app.modules.smc.types import Bar

RSI_NEUTRAL = 50.0
RSI_MAX = 100.0


def simple_return(bars: Sequence[Bar], periods: int) -> float | None:
    """最後一根收盤價相對於 `periods` 根之前收盤價的報酬率。"""
    if len(bars) <= periods or bars[-1 - periods].close <= 0:
        return None
    return bars[-1].close / bars[-1 - periods].close - 1.0


def log_return(bars: Sequence[Bar], periods: int = 1) -> float | None:
    value = simple_return(bars, periods)
    return None if value is None or value <= -1.0 else math.log1p(value)


def rsi(bars: Sequence[Bar], period: int = 14) -> float | None:
    """最近 `period` 次收盤變動的 RSI（簡單平均）。沒有任何變動時為 50。"""
    if len(bars) <= period:
        return None
    closes = [bar.close for bar in bars[-period - 1 :]]
    changes = [after - before for before, after in pairwise(closes)]
    gains = sum(change for change in changes if change > 0)
    losses = -sum(change for change in changes if change < 0)
    if gains == 0 and losses == 0:
        return RSI_NEUTRAL
    return RSI_MAX * gains / (gains + losses)


def volatility(bars: Sequence[Bar], period: int = 20) -> float | None:
    """最近 `period` 個對數報酬率的標準差（母體標準差）。"""
    if len(bars) <= period:
        return None
    closes = [bar.close for bar in bars[-period - 1 :]]
    if any(close <= 0 for close in closes):
        return None
    returns = [math.log(after / before) for before, after in pairwise(closes)]
    mean = sum(returns) / period
    return math.sqrt(sum((value - mean) ** 2 for value in returns) / period)


def volume_ratio(bars: Sequence[Bar], period: int = 20) -> float | None:
    """最後一根的成交量是「之前 `period` 根平均成交量」的幾倍。"""
    if len(bars) <= period:
        return None
    average = sum(bar.volume for bar in bars[-period - 1 : -1]) / period
    return bars[-1].volume / average if average > 0 else None


def volume_change(bars: Sequence[Bar]) -> float | None:
    """最後一根的成交量相對於前一根的變化率。"""
    if len(bars) < 2 or bars[-2].volume <= 0:
        return None
    return bars[-1].volume / bars[-2].volume - 1.0


def candle_shape(bar: Bar) -> dict[str, float | None]:
    """實體與上下影線各占整根 K 線範圍的比例；沒有範圍（四個價格相同）時為 None。"""
    if bar.range <= 0:
        return {"body_ratio": None, "upper_wick_ratio": None, "lower_wick_ratio": None}
    return {
        "body_ratio": bar.body / bar.range,
        "upper_wick_ratio": (bar.high - max(bar.open, bar.close)) / bar.range,
        "lower_wick_ratio": (min(bar.open, bar.close) - bar.low) / bar.range,
    }
