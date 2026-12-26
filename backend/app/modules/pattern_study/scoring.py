"""把每個事件和條件相同的隨機時刻比較，再合併成效果大小、區間與多重比較修正後的 p 值。"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from app.core.timeframes import Timeframe
from app.modules.pattern_study.hypotheses import PatternEvent
from app.modules.pattern_study.path import PricePath, average_true_range
from app.modules.smc.types import Bar

SECONDS_PER_DAY = 86400.0
MIN_BLOCKS = 8
ROUNDS = 2000
STUDY_FRAMES = {
    Timeframe.H1: (Timeframe.H4, 30.0, 7.0),
    Timeframe.H4: (Timeframe.D1, 90.0, 28.0),
    Timeframe.D1: (Timeframe.D1, 180.0, 56.0),
}
"""時間框架：（判斷趨勢用的大週期、對照的時間範圍、重抽的區塊），後兩者的單位是天。"""


@dataclass(frozen=True, slots=True)
class StudySettings:
    distance_atr: float = 1.0
    horizon_bars: int = 48
    controls: int = 20
    control_window_days: float = 30.0
    block_days: float = 7.0
    seed: int = 7


@dataclass(frozen=True, slots=True)
class Score:
    """`hit`：事件的結果；`expected`：同方向、同距離的隨機時刻的命中比例。"""

    hypothesis: str
    block: int
    hit: float
    expected: float
    index: int = -1
    side: int = 0


@dataclass(frozen=True, slots=True)
class Effect:
    count: int
    hit_rate: float
    expected_rate: float
    difference: float
    low: float | None
    high: float | None
    p_value: float | None


class Market:
    """一個商品、一個時間框架：可以對任意一根 K 線問「從這裡起算會怎樣」。"""

    def __init__(self, bars: Sequence[Bar], path: PricePath, settings: StudySettings) -> None:
        self._path = path
        self._settings = settings
        self._closes = np.array([bar.close for bar in bars])
        self._times = np.array([bar.close_time.timestamp() for bar in bars])
        self._atr = average_true_range(bars)
        bar_seconds = (bars[0].close_time - bars[0].open_time).total_seconds()
        self._horizon = settings.horizon_bars * bar_seconds

    def candidates(self, start: float, end: float) -> NDArray[np.int64]:
        """範圍內、結尾留有足夠資料的 K 線（區域型要先等回測，再等結果，所以留兩倍）。"""
        last = min(end, float(self._path.times[-1])) - 2 * self._horizon
        return np.flatnonzero((self._times >= start) & (self._times < last) & ~np.isnan(self._atr))

    def depth(self, event: PatternEvent) -> float | None:
        """事件的價位離收盤價幾個 ATR。"""
        if event.edge is None:
            return None
        return event.side * (self._closes[event.index] - event.edge) / self._atr[event.index]

    def outcome(self, index: int, side: int, depth: float | None) -> bool | None:
        unit, moment = self._atr[index], self._times[index]
        entry = self._closes[index] - side * (depth or 0.0) * unit
        start: int | None = self._path.index_at(moment)
        if depth is not None:
            start = self._path.touch(moment, entry, side, self._horizon)
        if start is None:
            return None
        distance = self._settings.distance_atr * unit
        return self._path.race(
            start, entry, side, distance, self._horizon, touched=depth is not None
        )

    def score(self, events: Sequence[PatternEvent], allowed: NDArray[np.int64]) -> list[Score]:
        rng = np.random.default_rng(self._settings.seed)
        usable = set(allowed.tolist())
        window = self._settings.control_window_days * SECONDS_PER_DAY
        allowed_times = self._times[allowed]
        scores: list[Score] = []
        for event in events:
            if event.index not in usable:
                continue
            depth = self.depth(event)
            hit = self.outcome(event.index, event.side, depth)
            if hit is None:
                continue
            moment = self._times[event.index]
            first, last = np.searchsorted(allowed_times, [moment - window, moment + window])
            picks = rng.choice(allowed[first:last], self._settings.controls)
            results = [self.outcome(int(pick), event.side, depth) for pick in picks]
            known = [value for value in results if value is not None]
            if known:
                block = int(moment // (self._settings.block_days * SECONDS_PER_DAY))
                scores.append(
                    Score(
                        event.hypothesis,
                        block,
                        float(hit),
                        float(np.mean(known)),
                        event.index,
                        event.side,
                    )
                )
        return scores


def summarize(scores: Sequence[Score], seed: int = 7) -> Effect | None:
    """以時間區塊重抽：同一段行情裡的事件（包含不同商品）彼此相關，不能當成獨立樣本。"""
    if not scores:
        return None
    hits = np.array([item.hit for item in scores])
    expected = np.array([item.expected for item in scores])
    difference = hits - expected
    _, block = np.unique([item.block for item in scores], return_inverse=True)
    totals, counts = np.bincount(block, difference), np.bincount(block)
    low = high = p_value = None
    if len(counts) >= MIN_BLOCKS:
        rng = np.random.default_rng(seed)
        picks = rng.integers(0, len(counts), (ROUNDS, len(counts)))
        means = totals[picks].sum(axis=1) / counts[picks].sum(axis=1)
        low, high = (float(value) for value in np.percentile(means, [2.5, 97.5]))
        error = float(means.std())
        if error > 0:
            p_value = math.erfc(abs(float(difference.mean())) / error / math.sqrt(2))
    return Effect(
        count=len(scores),
        hit_rate=float(hits.mean()),
        expected_rate=float(expected.mean()),
        difference=float(difference.mean()),
        low=low,
        high=high,
        p_value=p_value,
    )


def holm[Key](p_values: Mapping[Key, float]) -> dict[Key, float]:
    """Holm 修正：一次檢驗很多假設時，控制「至少一個是碰巧」的機率。"""
    adjusted: dict[Key, float] = {}
    largest = 0.0
    ordered = sorted(p_values.items(), key=lambda item: item[1])
    for position, (key, value) in enumerate(ordered):
        largest = max(largest, min(1.0, value * (len(ordered) - position)))
        adjusted[key] = largest
    return adjusted
