"""Power of Three：亞洲時段盤整 → 假突破後收回 → 反方向的 Displacement。

定義在計算結果之前寫定，見 `docs/concepts/PO3_STUDY.md`。只使用成立當下已經收盤的 15 分鐘 K 線。
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from zoneinfo import ZoneInfo

import numpy as np
from numpy.typing import NDArray

from app.modules.pattern_study.path import average_true_range
from app.modules.smc.config import DisplacementConfig
from app.modules.smc.displacement import detect_displacement
from app.modules.smc.types import Bar, Direction

ZONE = ZoneInfo("America/New_York")
ASIA_HOUR = 20
ASIA_BARS = 16
OPEN_HOUR = 2
SWEEP_HOUR = 10
CONFIRM_HOUR = 11
RANGE_DAYS = 20
"""盤整要不大於之前幾個亞洲時段寬度的中位數。"""


@dataclass(frozen=True, slots=True)
class Range:
    high: float
    low: float

    @property
    def width(self) -> float:
        return self.high - self.low


@dataclass(frozen=True, slots=True)
class Po3:
    """第 `index` 根 K 線收盤時成立；`side` 是預測方向，`target` 是盤整區間的另一端。"""

    index: int
    side: int
    target: float


@dataclass(frozen=True, slots=True)
class LocalTime:
    day: date
    hour: int


def local_times(bars: Sequence[Bar]) -> list[LocalTime]:
    """每根 K 線開盤的紐約日期與小時。"""
    opened = (bar.open_time.astimezone(ZONE) for bar in bars)
    return [LocalTime(item.date(), item.hour) for item in opened]


def displacement_sides(bars: Sequence[Bar]) -> NDArray[np.int64]:
    """每根 K 線是不是 Displacement：+1 向上、-1 向下、0 不是。規則與引擎的預設相同。"""
    config = DisplacementConfig()
    atr = average_true_range(bars)
    sides = np.zeros(len(bars), dtype=np.int64)
    for index in range(1, len(bars)):
        before = atr[index - 1]
        unit = None if np.isnan(before) else float(before)
        found = detect_displacement(bars[index], unit, None, config)
        if found is not None:
            sides[index] = 1 if found.direction is Direction.BULLISH else -1
    return sides


def in_window(times: Sequence[LocalTime]) -> NDArray[np.bool_]:
    """假突破與確認可能發生的時段；兩種對照也只從這裡選。"""
    return np.array([OPEN_HOUR <= item.hour < CONFIRM_HOUR for item in times])


def find_po3(
    bars: Sequence[Bar], times: Sequence[LocalTime], sides: NDArray[np.int64]
) -> list[Po3]:
    """每天最多一次。"""
    by_day: dict[date, list[int]] = {}
    for index, item in enumerate(times):
        by_day.setdefault(item.day, []).append(index)
    found: list[Po3] = []
    widths: list[float] = []
    for day in sorted(by_day):
        evening = [i for i in by_day.get(day - timedelta(days=1), []) if times[i].hour >= ASIA_HOUR]
        if len(evening) != ASIA_BARS:
            continue
        asia = Range(max(bars[i].high for i in evening), min(bars[i].low for i in evening))
        recent = widths[-RANGE_DAYS:]
        widths.append(asia.width)
        if len(recent) < RANGE_DAYS or not 0 < asia.width <= float(np.median(recent)):
            continue
        event = _read_day(bars, times, sides, by_day[day], asia)
        if event is not None:
            found.append(event)
    return found


def _read_day(
    bars: Sequence[Bar],
    times: Sequence[LocalTime],
    sides: NDArray[np.int64],
    indices: Sequence[int],
    asia: Range,
) -> Po3 | None:
    side, is_back = 0, False
    for index in indices:
        bar, hour = bars[index], times[index].hour
        if hour >= CONFIRM_HOUR:
            return None
        above, below = bar.high > asia.high, bar.low < asia.low
        if above and below:
            return None
        if side == 0:
            if not above and not below:
                continue
            if not OPEN_HOUR <= hour < SWEEP_HOUR:
                return None  # 太早就突破，或過了假突破的時段
            side = 1 if below else -1
        elif above if side > 0 else below:
            return None  # 另一端也被越過
        is_inside = bar.close > asia.low if side > 0 else bar.close < asia.high
        if not is_back:
            depth = asia.low - bar.low if side > 0 else bar.high - asia.high
            if hour >= SWEEP_HOUR or depth > asia.width:
                return None  # 太晚收回，或是真突破；深度只算到收回那一根
            is_back = is_inside
        if is_back and is_inside and sides[index] == side:
            return Po3(index, side, asia.high if side > 0 else asia.low)
    return None
