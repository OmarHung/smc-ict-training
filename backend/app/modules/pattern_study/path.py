"""價格路徑：由較小時間框架的 K 線判斷「先到哪一邊」。

`side`：+1 預測向上、-1 預測向下。所有函式只讀取起點之後的 K 線。
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta

import numpy as np
from numpy.typing import NDArray

from app.core.timeframes import Timeframe
from app.modules.smc.types import Bar

ATR_PERIOD = 14
_NEVER = -1


def resample(bars: Sequence[Bar], timeframe: Timeframe) -> list[Bar]:
    """合併成較大的時間框架（UTC 對齊）。缺了任何一根的那一段不產生 K 線。"""
    if not bars:
        return []
    step = bars[0].close_time - bars[0].open_time
    expected = timeframe.delta // step
    groups: dict[object, list[Bar]] = {}
    for bar in bars:
        groups.setdefault(timeframe.floor(bar.open_time), []).append(bar)
    return [
        Bar(
            open_time=opened,
            close_time=opened + timeframe.delta,
            open=group[0].open,
            high=max(bar.high for bar in group),
            low=min(bar.low for bar in group),
            close=group[-1].close,
            volume=sum(bar.volume for bar in group),
        )
        for opened, group in groups.items()
        if len(group) == expected
    ]


def average_true_range(bars: Sequence[Bar]) -> NDArray[np.float64]:
    """每根 K 線收盤時的 ATR（簡單平均，含這一根）；資料不足時是 nan。"""
    result = np.full(len(bars), np.nan)
    if len(bars) < ATR_PERIOD:
        return result
    high = np.array([bar.high for bar in bars])
    low = np.array([bar.low for bar in bars])
    close = np.array([bar.close for bar in bars])
    previous = np.concatenate([close[:1], close[:-1]])
    ranges = np.maximum(high - low, np.maximum(abs(high - previous), abs(low - previous)))
    total = np.concatenate([[0.0], np.cumsum(ranges)])
    result[ATR_PERIOD - 1 :] = (total[ATR_PERIOD:] - total[:-ATR_PERIOD]) / ATR_PERIOD
    return result


def _first(mask: NDArray[np.bool_]) -> int:
    return int(mask.argmax()) if mask.any() else _NEVER


@dataclass(frozen=True, slots=True, eq=False)
class PricePath:
    """較小時間框架的 K 線，用來重播某個時刻之後的走勢。"""

    times: NDArray[np.float64]
    high: NDArray[np.float64]
    low: NDArray[np.float64]
    step_seconds: float

    @classmethod
    def from_bars(cls, bars: Sequence[Bar]) -> "PricePath":
        step: timedelta = bars[0].close_time - bars[0].open_time
        return cls(
            times=np.array([bar.open_time.timestamp() for bar in bars]),
            high=np.array([bar.high for bar in bars]),
            low=np.array([bar.low for bar in bars]),
            step_seconds=step.total_seconds(),
        )

    def _window(self, start: int, until: float) -> slice:
        return slice(start, int(np.searchsorted(self.times, until)))

    def index_at(self, moment: float) -> int:
        return int(np.searchsorted(self.times, moment))

    def touch(self, moment: float, price: float, side: int, seconds: float) -> int | None:
        """`moment` 之後第一次回到 `price` 的位置；side=+1 時價格由上方落下。"""
        window = self._window(self.index_at(moment), moment + seconds)
        mask = self.low[window] <= price if side > 0 else self.high[window] >= price
        found = _first(mask)
        return None if found == _NEVER else window.start + found

    def race(
        self, start: int, entry: float, side: int, distance: float, seconds: float, *, touched: bool
    ) -> bool | None:
        """先往預測方向走 `distance`（True）還是先往反方向（False）；期限內都沒到是 None。

        同一根兩邊都到算 False。`touched`：起點那一根是觸價的 K 線，它的有利極端可能發生在
        觸價之前，所以不算。
        """
        if start >= len(self.times):
            return None
        window = self._window(start, self.times[start] + seconds)
        up = self.high[window] >= entry + distance
        down = self.low[window] <= entry - distance
        good, bad = (up, down) if side > 0 else (down, up)
        if touched:
            good = np.concatenate([[False], good[1:]])
        first_good, first_bad = _first(good), _first(bad)
        if first_good == _NEVER:
            return None if first_bad == _NEVER else False
        return first_bad == _NEVER or first_good < first_bad
