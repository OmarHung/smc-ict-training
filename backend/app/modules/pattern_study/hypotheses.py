"""事先寫定的假設，以及由規則引擎的輸出找出符合每個假設的事件。

假設在看到結果之前就要寫在這裡；看過結果之後才修改的，必須換一段沒用過的資料重新驗證。
"""

from bisect import bisect_right
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, replace
from datetime import datetime

from app.modules.smc.config import SmcConfig
from app.modules.smc.engine import SmcEngine
from app.modules.smc.types import (
    Bar,
    BreakKind,
    Direction,
    EngineEvent,
    EventType,
    LiquidityKind,
    LiquiditySide,
    Scope,
    ZoneKind,
)

DISPLACEMENT = "Displacement 後延續"
DISPLACEMENT_WITH_TREND = "Displacement 順著大週期趨勢後延續"
BOS_DISPLACEMENT = "外部 BOS 帶 Displacement 後延續"
CHOCH = "外部 CHoCH（protected）後反轉成立"
SWEEP_MSS = "先 Sweep 再 MSS 後反轉成立"
SWEEP = "主要流動性 Sweep 後反轉"
FVG = "FVG（帶 Displacement）回測後反應"
FVG_WITH_TREND = "FVG（帶 Displacement）順著大週期趨勢回測後反應"
ORDER_BLOCK = "Order Block（protected）回測後反應"
ORDER_BLOCK_WITH_TREND = "Order Block（protected）順著大週期趨勢回測後反應"
HYPOTHESES = (
    DISPLACEMENT,
    DISPLACEMENT_WITH_TREND,
    BOS_DISPLACEMENT,
    CHOCH,
    SWEEP_MSS,
    SWEEP,
    FVG,
    FVG_WITH_TREND,
    ORDER_BLOCK,
    ORDER_BLOCK_WITH_TREND,
)
_MAJOR_PERIODS = frozenset(
    {LiquidityKind.PREVIOUS_DAY, LiquidityKind.PREVIOUS_WEEK, LiquidityKind.PREVIOUS_MONTH}
)
DEFAULT = SmcConfig()
PROTECTED = replace(DEFAULT, structure=replace(DEFAULT.structure, choch_reference="protected"))
TrendAt = Callable[[datetime], Direction | None]


@dataclass(frozen=True, slots=True)
class PatternEvent:
    """第 `index` 根 K 線收盤時成立。`edge` 是要等價格回來的價位；None 表示由收盤價起算。"""

    hypothesis: str
    index: int
    side: int
    edge: float | None = None


def _side(direction: Direction) -> int:
    return 1 if direction is Direction.BULLISH else -1


def _from_default(event: EngineEvent) -> Iterator[tuple[str, int, float | None]]:
    item = event.subject
    if event.type is EventType.DISPLACEMENT:
        yield DISPLACEMENT, _side(item.direction), None
        yield DISPLACEMENT_WITH_TREND, _side(item.direction), None
    elif event.type is EventType.STRUCTURE_BREAK:
        if item.kind is BreakKind.BOS and item.scope is Scope.EXTERNAL and item.with_displacement:
            yield BOS_DISPLACEMENT, _side(item.direction), None
        if item.kind is BreakKind.MSS and item.after_sweep:
            yield SWEEP_MSS, _side(item.direction), None
    elif event.type is EventType.LIQUIDITY_SWEEP:
        if item.kind in _MAJOR_PERIODS or (
            item.kind is LiquidityKind.SWING and item.scope is Scope.EXTERNAL
        ):
            yield SWEEP, -1 if item.side is LiquiditySide.BUY_SIDE else 1, None
    elif event.type is EventType.ZONE_CREATED and (
        item.kind is ZoneKind.FVG and item.with_displacement
    ):
        side = _side(item.direction)
        edge = item.top if side > 0 else item.bottom
        yield FVG, side, edge
        yield FVG_WITH_TREND, side, edge


def _from_protected(event: EngineEvent) -> Iterator[tuple[str, int, float | None]]:
    item = event.subject
    if event.type is EventType.STRUCTURE_BREAK:
        if item.kind is BreakKind.CHOCH and item.scope is Scope.EXTERNAL:
            yield CHOCH, _side(item.direction), None
    elif event.type is EventType.ZONE_CREATED and item.kind is ZoneKind.ORDER_BLOCK:
        side = _side(item.direction)
        edge = item.top if side > 0 else item.bottom
        yield ORDER_BLOCK, side, edge
        yield ORDER_BLOCK_WITH_TREND, side, edge


_NEEDS_TREND = frozenset({DISPLACEMENT_WITH_TREND, FVG_WITH_TREND, ORDER_BLOCK_WITH_TREND})


def find_events(bars: Sequence[Bar], trend_at: TrendAt) -> list[PatternEvent]:
    """逐根執行規則引擎。同一根 K 線、同一個假設、同一方向只算一次（多個價位同時被掃掉等）。"""
    found: dict[tuple[str, int, int, float | None], PatternEvent] = {}
    for config, select in ((DEFAULT, _from_default), (PROTECTED, _from_protected)):
        engine = SmcEngine(config)
        for index, bar in enumerate(bars):
            for event in engine.on_bar(bar):
                for name, side, edge in select(event):
                    if name in _NEEDS_TREND:
                        trend = trend_at(bar.close_time)
                        if trend is None or _side(trend) != side:
                            continue
                    if edge is not None and side * (bar.close - edge) < 0:
                        continue  # 價格已經在區域裡面或另一側，沒有「回測」
                    key = (name, index, side, edge)
                    found.setdefault(key, PatternEvent(name, index, side, edge))
    return list(found.values())


def trend_reader(bars: Sequence[Bar]) -> TrendAt:
    """外部結構的趨勢；只看查詢時刻之前（含）已經收盤的 K 線。"""
    engine = SmcEngine(PROTECTED)
    closes: list[datetime] = []
    trends: list[Direction | None] = []
    for bar in bars:
        engine.on_bar(bar)
        closes.append(bar.close_time)
        trends.append(engine.trend(Scope.EXTERNAL))

    def read(moment: datetime) -> Direction | None:
        position = bisect_right(closes, moment)
        return trends[position - 1] if position else None

    return read
