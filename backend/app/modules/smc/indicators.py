"""規則引擎用的滾動指標。

使用方式固定為「先讀值、再送入新的 K 線」，所以讀到的值只包含更早的 K 線，
判斷某一根 K 線時不會把它自己算進平均裡。
"""

from collections import deque

from app.modules.smc.types import Bar


class RollingMean:
    """最近 `period` 個數值的簡單平均；資料不足 `period` 個時為 None。"""

    def __init__(self, period: int) -> None:
        if period < 1:
            raise ValueError("period 必須 >= 1")
        self._period = period
        self._values: deque[float] = deque(maxlen=period)
        self._total = 0.0

    @property
    def value(self) -> float | None:
        if len(self._values) < self._period:
            return None
        return self._total / self._period

    def push(self, value: float) -> None:
        if len(self._values) == self._period:
            self._total -= self._values[0]
        self._values.append(value)
        self._total += value


class RollingAtr:
    """最近 `period` 根 K 線 True Range 的簡單平均（不是 Wilder 平滑）。"""

    def __init__(self, period: int) -> None:
        self._mean = RollingMean(period)
        self._previous_close: float | None = None

    @property
    def value(self) -> float | None:
        return self._mean.value

    def push(self, bar: Bar) -> None:
        true_range = bar.high - bar.low
        if self._previous_close is not None:
            true_range = max(
                true_range,
                abs(bar.high - self._previous_close),
                abs(bar.low - self._previous_close),
            )
        self._mean.push(true_range)
        self._previous_close = bar.close
