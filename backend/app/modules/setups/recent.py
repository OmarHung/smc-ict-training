"""模型的短期記憶：最近的 Sweep、結構突破、Displacement 與 K 線。

模型逐根 K 線被呼叫，每次只看得到「這一根」確認的結果；要判斷「先掃單、再轉向、再留下缺口」
這種跨越多根 K 線的型態，就得自己記住前面發生過什麼。這裡只記錄已經確認的結果，
所以用它判斷出來的型態不會包含未來的資料。
"""

from collections import deque
from collections.abc import Collection
from datetime import datetime

from app.core.trading import TradeDirection
from app.modules.setups.types import MarketContext
from app.modules.smc.types import (
    Bar,
    BreakKind,
    Direction,
    Displacement,
    EventType,
    LiquidityLevel,
    LiquiditySide,
    StructureBreak,
)

DEFAULT_CAPACITY = 500


class RecentEvents:
    def __init__(self, capacity: int = DEFAULT_CAPACITY) -> None:
        self._sweeps: deque[tuple[int, LiquidityLevel]] = deque(maxlen=capacity)
        self._breaks: deque[tuple[int, StructureBreak]] = deque(maxlen=capacity)
        self._displacements: deque[Displacement] = deque(maxlen=capacity)
        self._bars: deque[Bar] = deque(maxlen=capacity)

    def observe(self, context: MarketContext) -> None:
        """記下這根 K 線與它確認的結果。每根 K 線呼叫一次，而且要在判斷型態之前。"""
        self._bars.append(context.bar)
        for event in context.events:
            subject = event.subject
            if event.type is EventType.LIQUIDITY_SWEEP and isinstance(subject, LiquidityLevel):
                self._sweeps.append((context.index, subject))
            elif isinstance(subject, StructureBreak):
                self._breaks.append((context.index, subject))
            elif isinstance(subject, Displacement):
                self._displacements.append(subject)

    def latest_sweep(self, side: LiquiditySide, *, since: int) -> tuple[int, LiquidityLevel] | None:
        """第 `since` 根（含）之後，這一側最近一次的 Sweep：（第幾根 K 線, 被掃的價位）。"""
        for index, level in reversed(self._sweeps):
            if index < since:
                return None
            if level.side is side:
                return index, level
        return None

    def latest_break(
        self, direction: Direction, kinds: Collection[BreakKind], *, since: int
    ) -> tuple[int, StructureBreak] | None:
        """第 `since` 根（含）之後，這個方向、指定種類的最近一次結構突破。"""
        for index, found in reversed(self._breaks):
            if index < since:
                return None
            if found.direction is direction and found.kind in kinds:
                return index, found
        return None

    def has_displacement(self, direction: Direction, *, start: datetime, end: datetime) -> bool:
        """`start` 到 `end`（皆含，以 K 線的開盤時間計）之間有沒有這個方向的 Displacement。"""
        return any(
            item.direction is direction and start <= item.time <= end
            for item in self._displacements
        )

    def has_break(self, direction: Direction, *, start: datetime, end: datetime) -> bool:
        """`start` 到 `end`（皆含，以突破那根 K 線的開盤時間計）之間有沒有這個方向的結構突破。"""
        return any(
            found.direction is direction and start <= found.time <= end for _, found in self._breaks
        )

    def extreme_since(self, direction: TradeDirection, since: datetime) -> float | None:
        """收盤時間不早於 `since` 的 K 線裡，對這個方向最不利的價格：做多看最低價、做空看最高價。"""
        bars = [bar for bar in self._bars if bar.close_time >= since]
        if not bars:
            return None
        if direction is TradeDirection.LONG:
            return min(bar.low for bar in bars)
        return max(bar.high for bar in bars)
