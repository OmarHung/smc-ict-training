"""找出每一個要判斷的時刻：是哪些型態、型態本身的數字。只使用那根收盤當下已知的資料。

同一根、同一方向的多種型態合併成一筆，因為之後的走勢是同一個，分開算會重複。
"""

import math
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime

import numpy as np

from app.modules.pattern_net_all.spec import HYPOTHESES, RETURN_BARS, Kind
from app.modules.pattern_study.hypotheses import (
    DEFAULT,
    PROTECTED,
    _from_default,
    _from_protected,
)
from app.modules.pattern_study.path import average_true_range
from app.modules.pattern_study.po3 import displacement_sides, find_po3, local_times
from app.modules.smc.engine import SmcEngine
from app.modules.smc.types import Bar, EngineEvent, LiquidityLevel, StructureBreak, Zone

NUMBERS = (
    "fvg_width",
    "fvg_age",
    "fvg_depth",
    "fvg_distance",
    "fvg_strength",
    "ob_width",
    "ob_age",
    "ob_depth",
    "ob_distance",
    "break_distance",
    "break_age",
    "sweep_depth",
    "sweep_reclaim",
    "po3_target",
)
MAX_DEPTH = 5.0
"""一根 K 線穿過很窄的區域時，深度比例會很大，所以設上限。"""


@dataclass(slots=True)
class Moment:
    """第 `index` 根收盤時判斷；`numbers` 沒有的項目就是缺值。"""

    index: int
    side: int
    kinds: set[Kind] = field(default_factory=set)
    numbers: dict[str, float] = field(default_factory=dict)


class MomentFinder:
    def __init__(self, bars: Sequence[Bar]) -> None:
        self._bars = bars
        self._atr = average_true_range(bars)
        self._high = np.array([bar.high for bar in bars])
        self._low = np.array([bar.low for bar in bars])
        self._position = {bar.open_time: index for index, bar in enumerate(bars)}
        self._found: dict[tuple[int, int], Moment] = {}

    def find(self, base: Sequence[Bar] | None) -> list[Moment]:
        """`base` 是 15 分鐘 K 線，用來找 PO3；None 表示這個時間框架不做 PO3。"""
        for config, select in ((DEFAULT, _from_default), (PROTECTED, _from_protected)):
            engine = SmcEngine(config)
            for index, bar in enumerate(self._bars):
                for event in engine.on_bar(bar):
                    for name, side, edge in select(event):
                        if name in HYPOTHESES:
                            self._add(HYPOTHESES[name], index, side, edge, event)
        if base is not None:
            self._add_po3(base)
        return [self._found[key] for key in sorted(self._found)]

    def _put(self, kind: Kind, index: int, side: int, numbers: Mapping[str, float]) -> None:
        moment = self._found.setdefault((index, side), Moment(index, side))
        moment.kinds.add(kind)
        moment.numbers.update(numbers)

    def _add(
        self, kind: Kind, index: int, side: int, edge: float | None, event: EngineEvent
    ) -> None:
        item = event.subject
        if edge is None:
            self._put(kind, index, side, dict(self._event_numbers(item, index, side)))
            return
        if side * (self._bars[index].close - edge) < 0 or not isinstance(item, Zone):
            return  # 價格已經在區域裡面或另一側，沒有「回測」
        touched = self._first_return(index, side, edge)
        if touched is not None:
            self._put(kind, touched, side, dict(self._zone_numbers(kind, item, touched, side)))

    def _first_return(self, index: int, side: int, edge: float) -> int | None:
        window = slice(index + 1, index + 1 + RETURN_BARS)
        mask = self._low[window] <= edge if side > 0 else self._high[window] >= edge
        return index + 1 + int(mask.argmax()) if mask.any() else None

    def _event_numbers(self, item: object, index: int, side: int) -> Iterator[tuple[str, float]]:
        bar, unit = self._bars[index], self._atr[index]
        if isinstance(item, StructureBreak):
            yield "break_distance", side * (bar.close - item.level) / unit
            yield "break_age", self._age(item.level_time, index)
        elif isinstance(item, LiquidityLevel):
            extreme = bar.low if side > 0 else bar.high
            yield "sweep_depth", side * (item.price - extreme) / unit
            yield "sweep_reclaim", side * (bar.close - item.price) / unit

    def _zone_numbers(
        self, kind: Kind, zone: Zone, index: int, side: int
    ) -> Iterator[tuple[str, float]]:
        name = "fvg" if kind is Kind.FVG else "ob"
        bar, unit = self._bars[index], self._atr[index]
        edge = zone.top if side > 0 else zone.bottom
        extreme = bar.low if side > 0 else bar.high
        yield f"{name}_width", zone.size / unit
        yield f"{name}_age", self._age(zone.time, index)
        if zone.size > 0:
            yield f"{name}_depth", min(side * (edge - extreme) / zone.size, MAX_DEPTH)
        yield f"{name}_distance", side * (bar.close - edge) / unit
        if kind is Kind.FVG:
            middle = self._position[zone.time]
            yield "fvg_strength", self._bars[middle].body / self._atr[middle - 1]

    def _age(self, time: datetime, index: int) -> float:
        """幾根以前，取對數；形成的 K 線一定已經收盤。"""
        return math.log1p(index - self._position[time]) if time in self._position else math.nan

    def _add_po3(self, base: Sequence[Bar]) -> None:
        """成立時（含）之後第一根收盤的 K 線。"""
        closes = np.array([bar.close_time.timestamp() for bar in self._bars])
        for event in find_po3(base, local_times(base), displacement_sides(base)):
            moment = base[event.index].close_time.timestamp()
            index = int(np.searchsorted(closes, moment))
            if index < len(closes):
                distance = event.side * (event.target - self._bars[index].close)
                self._put(Kind.PO3, index, event.side, {"po3_target": distance / self._atr[index]})
