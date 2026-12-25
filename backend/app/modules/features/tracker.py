"""特徵用的事件追蹤：記住「最近一次發生」的各類分析結果。

規則引擎每根 K 線只回報那一根確認的結果；特徵要的是「距離上一次 BOS 幾根 K 線」
這類資訊，所以逐根累積。只累積已經確認的結果，因此在任何時刻讀到的都是當時已知的事。
"""

from collections.abc import Iterable

from app.modules.smc.types import (
    BreakKind,
    Direction,
    Displacement,
    EngineEvent,
    EventType,
    LiquidityKind,
    LiquidityLevel,
    LiquiditySide,
    Scope,
    StructureBreak,
    SwingKind,
    SwingPoint,
    Zone,
)

_ZONE_CLOSED = (EventType.ZONE_INVALIDATED, EventType.ZONE_EXPIRED)
_ZONE_OPEN = (EventType.ZONE_CREATED, EventType.ZONE_MITIGATED)
_PERIOD_KINDS = (LiquidityKind.PREVIOUS_DAY, LiquidityKind.PREVIOUS_WEEK)


class FeatureTracker:
    """一個時間框架的追蹤器。`index` 是那個時間框架的 K 線序號。"""

    def __init__(self) -> None:
        self.index = -1
        """最近一根已處理的 K 線序號。"""
        self.swings: dict[tuple[Scope, SwingKind], SwingPoint] = {}
        self.breaks: dict[BreakKind, tuple[int, Direction]] = {}
        self.sweeps: dict[LiquiditySide, int] = {}
        self.displacements: dict[Direction, tuple[int, float]] = {}
        """方向 →（第幾根 K 線, 實體是 ATR 的幾倍）。"""
        self.period_levels: dict[str, LiquidityLevel] = {}
        """PDH / PDL / PWH / PWL 最近一次的價位。"""
        self.equal_levels: dict[LiquiditySide, int] = dict.fromkeys(LiquiditySide, 0)
        """尚未被取走的 Equal Highs / Lows 價位數。"""
        self.open_zones: dict[int, Zone] = {}
        """尚未失效、也還沒過期的價格區域。"""

    def observe(self, index: int, events: Iterable[EngineEvent]) -> None:
        self.index = index
        for event in events:
            subject = event.subject
            if isinstance(subject, SwingPoint):
                self.swings[(subject.scope, subject.kind)] = subject
            elif isinstance(subject, StructureBreak):
                self.breaks[subject.kind] = (index, subject.direction)
            elif isinstance(subject, Displacement):
                self.displacements[subject.direction] = (index, subject.body_atr)
            elif isinstance(subject, Zone):
                self._observe_zone(event.type, subject)
            elif isinstance(subject, LiquidityLevel):
                self._observe_level(index, event.type, subject)

    def _observe_zone(self, event_type: EventType, zone: Zone) -> None:
        if event_type in _ZONE_OPEN:
            self.open_zones[zone.id] = zone
        elif event_type in _ZONE_CLOSED:
            self.open_zones.pop(zone.id, None)

    def _observe_level(self, index: int, event_type: EventType, level: LiquidityLevel) -> None:
        if event_type is EventType.LIQUIDITY_SWEEP:
            self.sweeps[level.side] = index
        elif event_type is EventType.LIQUIDITY_CREATED:
            if level.kind in _PERIOD_KINDS:
                self.period_levels[level.label] = level
            elif level.kind is LiquidityKind.EQUAL:
                self.equal_levels[level.side] += 1
        elif event_type is EventType.LIQUIDITY_RAID and level.kind is LiquidityKind.EQUAL:
            self.equal_levels[level.side] -= 1
