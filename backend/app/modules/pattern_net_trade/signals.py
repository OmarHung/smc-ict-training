"""最新行情上的型態：只用已經收盤的 K 線，不需要知道結果。"""

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from app.modules.pattern_net import spec as net_spec
from app.modules.pattern_net.dataset import MIRROR_SIGN, bar_context, bar_windows, mirror
from app.modules.pattern_net_trade.spec import DISTANCE_ATR, HORIZON_BARS, TIMEFRAME
from app.modules.pattern_net_trade.trades import Candles, Exit
from app.modules.pattern_study.hypotheses import TrendAt, find_events, trend_reader
from app.modules.pattern_study.path import average_true_range, resample
from app.modules.pattern_study.scoring import STUDY_FRAMES
from app.modules.research.catalog import PATTERNS
from app.modules.smc.types import Bar

HORIZON_SECONDS = HORIZON_BARS * TIMEFRAME.delta.total_seconds()


@dataclass(frozen=True, slots=True, eq=False)
class Signals:
    """每列一次型態。`windows` 已經依預測方向翻轉，可以直接交給模型。"""

    opened_at: NDArray[np.float64]
    side: NDArray[np.int64]
    entry: NDArray[np.float64]
    unit: NDArray[np.float64]
    windows: NDArray[np.float32]
    context: NDArray[np.float32]


def find_signals(
    base: Sequence[Bar], since: float, until: float, window: int = net_spec.NET.window
) -> Signals:
    """收盤時刻在 `since` 之後、`until` 之前的型態。"""
    bars = resample(base, TIMEFRAME)
    trend_at = trend_reader(resample(base, STUDY_FRAMES[TIMEFRAME][0]))
    return signals_from(bars, trend_at, since, until, window)


def signals_from(
    bars: Sequence[Bar], trend_at: TrendAt, since: float, until: float, window: int
) -> Signals:
    """同上，但直接使用已經合成好的 K 線。"""
    atr = average_true_range(bars)
    pattern = PATTERNS[net_spec.PATTERN].hypothesis
    events = sorted(
        (
            event
            for event in find_events(bars, trend_at)
            if event.hypothesis == pattern
            and since < bars[event.index].close_time.timestamp() < until
            and event.index >= window
            and atr[event.index] > 0
        ),
        key=lambda event: event.index,
    )
    index = np.array([event.index for event in events], dtype=np.int64)
    side = np.array([event.side for event in events], dtype=np.int64)
    windows = bar_windows(bars, index, window)
    flipped = mirror(windows, np.array(MIRROR_SIGN, dtype=np.float32))
    return Signals(
        opened_at=np.array([bars[item].close_time.timestamp() for item in index], np.float64),
        side=side,
        entry=np.array([bars[item].close for item in index], np.float64),
        unit=DISTANCE_ATR * atr[index],
        windows=np.where((side > 0)[:, None, None], windows, flipped),
        context=bar_context(bars, index),
    )


def leave_if_done(
    candles: Candles, moment: float, entry: float, side: int, unit: float
) -> tuple[Exit, float, float] | None:
    """已經出場就回傳原因、價格與時刻；還在場上是 None。"""
    end = float(candles.opened_at[-1]) + candles.step_seconds
    if moment >= end:
        return None
    left = candles.leave(moment, entry, side, unit, HORIZON_SECONDS)
    still_open = left[0] is Exit.TIMEOUT and end < moment + HORIZON_SECONDS
    return None if still_open else left
