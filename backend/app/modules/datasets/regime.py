"""市場狀態（Market Regime）：用固定的規則把「Setup 成立當下的大環境」分類。

兩個獨立的面向，都只用分類所在時間框架（預設 4H）裡**已經收盤**的 K 線：

- **趨勢**：效率比（Efficiency Ratio）＝ 最近 `trend_period` 根的「淨變動」除以
  「每一根變動的總和」。
  價格一路往同一個方向走，效率比接近 1；來回震盪則接近 0。
  效率比達到 `trend_threshold` 時，依淨變動的方向分成多頭趨勢或空頭趨勢，否則是盤整。
- **波動**：最近 `volatility_period` 根的平均真實波幅（占收盤價的比例），
  除以最近 `volatility_baseline` 根的平均。比值高於 `high_volatility_ratio` 是高波動，
  低於 `low_volatility_ratio` 是低波動，其餘是一般。

歷史資料還不夠時，該面向為 None（未知），不用較少的資料勉強分類。
這是規則式的第一階段分類；之後可以換成模型，但介面與「只用已收盤資料」的要求不變。
"""

import math
from collections import deque
from dataclasses import asdict, dataclass
from enum import StrEnum
from typing import Any

from app.core.timeframes import Timeframe
from app.modules.smc.types import Bar

MAX_PERIOD = 10_000
MAX_RATIO = 100.0


class TrendRegime(StrEnum):
    BULL = "bull_trend"
    BEAR = "bear_trend"
    SIDEWAY = "sideway"


class VolatilityRegime(StrEnum):
    HIGH = "high_volatility"
    NORMAL = "normal_volatility"
    LOW = "low_volatility"


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


@dataclass(frozen=True, slots=True)
class RegimeConfig:
    timeframe: Timeframe = Timeframe.H4
    """用哪個時間框架的 K 線分類。"""
    trend_period: int = 30
    trend_threshold: float = 0.3
    volatility_period: int = 14
    volatility_baseline: int = 90
    high_volatility_ratio: float = 1.25
    low_volatility_ratio: float = 0.8

    def __post_init__(self) -> None:
        ratios = (self.trend_threshold, self.high_volatility_ratio, self.low_volatility_ratio)
        _require(all(math.isfinite(value) for value in ratios), "門檻必須是有限的數值")
        _require(2 <= self.trend_period <= MAX_PERIOD, f"trend_period 必須介於 2 與 {MAX_PERIOD}")
        _require(0 < self.trend_threshold <= 1, "trend_threshold 必須 > 0 且 <= 1")
        _require(self.volatility_period >= 1, "volatility_period 必須 >= 1")
        _require(
            self.volatility_period < self.volatility_baseline <= MAX_PERIOD,
            f"volatility_baseline 必須大於 volatility_period，且不超過 {MAX_PERIOD}",
        )
        _require(
            1 < self.high_volatility_ratio <= MAX_RATIO,
            f"high_volatility_ratio 必須 > 1 且不超過 {MAX_RATIO:g}",
        )
        _require(0 < self.low_volatility_ratio < 1, "low_volatility_ratio 必須介於 0 與 1")

    def to_dict(self) -> dict[str, Any]:
        return {**asdict(self), "timeframe": self.timeframe.value}


@dataclass(frozen=True, slots=True)
class Regime:
    trend: TrendRegime | None
    volatility: VolatilityRegime | None
    efficiency_ratio: float | None
    volatility_ratio: float | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "trend": self.trend.value if self.trend else None,
            "volatility": self.volatility.value if self.volatility else None,
            "efficiency_ratio": self.efficiency_ratio,
            "volatility_ratio": self.volatility_ratio,
        }


class RegimeTracker:
    """逐根接收已收盤的 K 線；`current()` 是到最後一根為止的分類。"""

    def __init__(self, config: RegimeConfig | None = None) -> None:
        self._config = config or RegimeConfig()
        self._closes: deque[float] = deque(maxlen=self._config.trend_period + 1)
        # 真實波幅占收盤價的比例；第一根沒有前一根收盤價可以比較，不計入
        self._ranges: deque[float] = deque(maxlen=self._config.volatility_baseline)
        self._previous: Bar | None = None

    @property
    def config(self) -> RegimeConfig:
        return self._config

    def on_bar(self, bar: Bar) -> None:
        previous = self._previous
        if previous is not None:
            if bar.open_time < previous.close_time:
                raise ValueError("K 線必須依時間順序送入")
            true_range = max(
                bar.high - bar.low, abs(bar.high - previous.close), abs(bar.low - previous.close)
            )
            self._ranges.append(true_range / bar.close if bar.close > 0 else 0.0)
        self._closes.append(bar.close)
        self._previous = bar

    def current(self) -> Regime:
        efficiency, trend = self._trend()
        ratio, volatility = self._volatility()
        return Regime(trend, volatility, efficiency, ratio)

    def _trend(self) -> tuple[float | None, TrendRegime | None]:
        closes = self._closes
        if len(closes) < self._config.trend_period + 1:
            return None, None
        net = closes[-1] - closes[0]
        path = sum(abs(closes[index] - closes[index - 1]) for index in range(1, len(closes)))
        efficiency = abs(net) / path if path > 0 else 0.0
        if efficiency < self._config.trend_threshold:
            return efficiency, TrendRegime.SIDEWAY
        return efficiency, TrendRegime.BULL if net > 0 else TrendRegime.BEAR

    def _volatility(self) -> tuple[float | None, VolatilityRegime | None]:
        config, ranges = self._config, self._ranges
        if len(ranges) < config.volatility_baseline:
            return None, None
        baseline = sum(ranges) / len(ranges)
        recent = sum(list(ranges)[-config.volatility_period :]) / config.volatility_period
        if baseline <= 0:
            return None, None  # 整段期間價格完全沒有動：無從比較
        ratio = recent / baseline
        if ratio >= config.high_volatility_ratio:
            return ratio, VolatilityRegime.HIGH
        if ratio <= config.low_volatility_ratio:
            return ratio, VolatilityRegime.LOW
        return ratio, VolatilityRegime.NORMAL
