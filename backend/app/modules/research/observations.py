"""把型態的每一次出現變成一筆觀察：當時就知道的特徵，以及之後有沒有做到它的原理。

特徵只讀取型態那根 K 線（含）以前的資料；結果只用來評分，不會進到特徵。
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

import numpy as np

from app.core.timeframes import Timeframe
from app.modules.pattern_study.hypotheses import SWEEP, TrendAt, find_events, trend_reader
from app.modules.pattern_study.path import PricePath, average_true_range, resample
from app.modules.pattern_study.scoring import STUDY_FRAMES, Market, StudySettings
from app.modules.research.catalog import Pattern
from app.modules.research.conditions import FeatureValue
from app.modules.smc.types import Bar, Direction

VOLUME_BARS = 20
RANK_BARS = 180
RANGE_BARS = 50
RUN_UP_BARS = 20
SWEEP_BARS = 10
SATURDAY = 5
_SESSIONS = ((7, "asia"), (13, "london"), (21, "new_york"), (24, "late"))


@dataclass(frozen=True, slots=True)
class Observation:
    year: int
    block: int
    hit: float
    expected: float
    values: Mapping[str, FeatureValue]
    index: int = -1
    side: int = 0

    @property
    def edge(self) -> float:
        """比條件相同的隨機時刻多命中多少。"""
        return self.hit - self.expected


def _session(opened: datetime) -> str:
    return next(name for limit, name in _SESSIONS if opened.hour < limit)


class FeatureReader:
    """一個商品、一個時間框架：任意一根 K 線收盤時的特徵。"""

    def __init__(
        self, bars: Sequence[Bar], trend_at: TrendAt, sweeps: Mapping[int, Sequence[int]]
    ) -> None:
        self._bars = bars
        self._trend_at = trend_at
        self._sweeps = {side: np.array(sorted(items)) for side, items in sweeps.items()}
        self._atr = average_true_range(bars)
        self._high = np.array([bar.high for bar in bars])
        self._low = np.array([bar.low for bar in bars])
        self._close = np.array([bar.close for bar in bars])
        self._volume = np.array([bar.volume for bar in bars])

    def read(self, index: int, side: int) -> dict[str, FeatureValue]:
        bar = self._bars[index]
        opened = bar.open_time.astimezone(UTC)
        return {
            "body_atr": self._ratio(side * (bar.close - bar.open), index - 1),
            "close_strength": _position(bar.close, bar.low, bar.high, side),
            "volume_ratio": self._volume_ratio(index),
            "volatility_rank": self._volatility_rank(index),
            "atr_percent": self._atr_percent(index),
            "range_position": self._range_position(index, side),
            "run_up_atr": self._run_up(index, side),
            "higher_trend": self._trend(bar.close_time, side),
            "session": _session(opened),
            "direction": "bullish" if side > 0 else "bearish",
            "after_sweep": self._after_sweep(index, side),
            "is_weekend": opened.weekday() >= SATURDAY,
        }

    def _ratio(self, distance: float, index: int) -> float | None:
        """距離是 `index` 那根收盤時 ATR 的幾倍。"""
        unit = self._atr[index] if index >= 0 else np.nan
        return float(distance / unit) if unit > 0 else None

    def _volume_ratio(self, index: int) -> float | None:
        if index < VOLUME_BARS:
            return None
        average = float(self._volume[index - VOLUME_BARS : index].mean())
        return float(self._volume[index]) / average if average > 0 else None

    def _volatility_rank(self, index: int) -> float | None:
        if index < RANK_BARS:
            return None
        past = self._atr[index - RANK_BARS : index]
        return None if np.isnan(past).any() else float((past < self._atr[index]).mean())

    def _atr_percent(self, index: int) -> float | None:
        unit, close = self._atr[index], self._close[index]
        return float(100 * unit / close) if unit > 0 and close > 0 else None

    def _range_position(self, index: int, side: int) -> float | None:
        if index + 1 < RANGE_BARS:
            return None
        window = slice(index + 1 - RANGE_BARS, index + 1)
        low, high = float(self._low[window].min()), float(self._high[window].max())
        return _position(float(self._close[index]), low, high, side)

    def _run_up(self, index: int, side: int) -> float | None:
        if index < RUN_UP_BARS + 1:
            return None
        moved = self._close[index - 1] - self._close[index - 1 - RUN_UP_BARS]
        return self._ratio(float(side * moved), index - 1)

    def _trend(self, moment: datetime, side: int) -> str:
        trend = self._trend_at(moment)
        if trend is None:
            return "none"
        return "aligned" if (trend is Direction.BULLISH) == (side > 0) else "against"

    def _after_sweep(self, index: int, side: int) -> bool:
        items = self._sweeps.get(side)
        if items is None:
            return False
        first, last = np.searchsorted(items, [index - SWEEP_BARS + 1, index + 1])
        return bool(last > first)


def _position(value: float, low: float, high: float, side: int) -> float | None:
    if high <= low:
        return None
    share = (value - low) / (high - low)
    return share if side > 0 else 1.0 - share


def observe(
    base: Sequence[Bar], timeframe: Timeframe, pattern: Pattern, start: datetime, end: datetime
) -> list[Observation]:
    """一個商品在範圍內的所有觀察。`base` 是判斷先後用的較小時間框架 K 線。"""
    higher, window, block = STUDY_FRAMES[timeframe]
    bars = resample(base, timeframe)
    if not bars:
        return []
    trend_at = trend_reader(resample(base, higher))
    events = find_events(bars, trend_at)
    sweeps: dict[int, list[int]] = {1: [], -1: []}
    for event in events:
        if event.hypothesis == SWEEP:
            sweeps[event.side].append(event.index)
    settings = StudySettings(control_window_days=window, block_days=block)
    market = Market(bars, PricePath.from_bars(base), settings)
    allowed = market.candidates(start.timestamp(), end.timestamp())
    reader = FeatureReader(bars, trend_at, sweeps)
    chosen = [event for event in events if event.hypothesis == pattern.hypothesis]
    return [
        Observation(
            year=bars[score.index].close_time.astimezone(UTC).year,
            block=score.block,
            hit=score.hit,
            expected=score.expected,
            values=reader.read(score.index, score.side),
            index=score.index,
            side=score.side,
        )
        for score in market.score(chosen, allowed)
    ]
