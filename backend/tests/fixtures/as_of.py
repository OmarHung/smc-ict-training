"""「當下」的大週期狀態：獨立於被測流程的對照算法，給資料洩漏測試使用。

被測流程把各時間框架的 K 線合併成一條序列再逐根處理；大週期的 K 線如果被提早送進引擎
（還沒收盤就看得到），Setup 的 HTF Bias 與特徵就會用到未來的資料。這裡不經過合併，
只把大週期的 K 線單獨跑一遍，記下每一根收盤之後的狀態；查詢某個時刻時，只取收盤時間
不晚於它的那一根。兩邊的結果必須一樣。
"""

import bisect
from collections.abc import Callable, Sequence
from datetime import datetime
from typing import TypeVar

from app.modules.datasets.regime import Regime, RegimeConfig, RegimeTracker
from app.modules.smc.config import SmcConfig
from app.modules.smc.engine import SmcEngine
from app.modules.smc.types import Bar, Direction, Scope

StateT = TypeVar("StateT")


def _as_of(
    bars: Sequence[Bar], states: Sequence[StateT], initial: StateT
) -> Callable[[datetime], StateT]:
    closes = [bar.close_time for bar in bars]

    def at(moment: datetime) -> StateT:
        count = bisect.bisect_right(closes, moment)  # 收盤時間 <= moment 的根數
        return states[count - 1] if count else initial

    return at


def trend_as_of(bars: Sequence[Bar], config: SmcConfig) -> Callable[[datetime], Direction | None]:
    """某個時刻的外部結構趨勢：只用那時已經收盤的 K 線。"""
    engine = SmcEngine(config)
    trends: list[Direction | None] = []
    for bar in bars:
        engine.on_bar(bar)
        trends.append(engine.trend(Scope.EXTERNAL))
    return _as_of(bars, trends, None)


def regime_as_of(bars: Sequence[Bar], config: RegimeConfig) -> Callable[[datetime], Regime]:
    """某個時刻的市場狀態：只用那時已經收盤的 K 線。"""
    tracker = RegimeTracker(config)
    initial = tracker.current()
    regimes: list[Regime] = []
    for bar in bars:
        tracker.on_bar(bar)
        regimes.append(tracker.current())
    return _as_of(bars, regimes, initial)
