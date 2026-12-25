"""Liquidity Sweep + MSS + FVG。

核心型態（以做多為例，做空完全對稱）：

1. 下方（賣方）流動性被掃：價格跌破某個流動性價位後收回（規則引擎的 Sweep）。
2. 之後出現向上的 MSS（逆勢突破，而且伴隨 Displacement）。
3. 這段向上的走勢留下向上的 FVG，而且 FVG 還沒有被回測。

三件事都確認的那根 K 線收盤時，型態成立。從 Sweep 到成立最多 `max_pattern_bars` 根 K 線。
同一次 Sweep 只產生一個 Setup：之後同一段走勢再留下的 FVG 不會重複提出。

- 進場區域：那個 FVG。
- 停損依據：從價位被越過的那根 K 線起，到型態成立為止的最低價（掃單的極值）。
- 結構目標：無（停利用風險倍數或流動性）。
"""

from collections import deque
from dataclasses import dataclass
from typing import Any

from app.modules.setups.definition import SetupDefinition
from app.modules.setups.models.base import SetupModel
from app.modules.setups.recent import RecentEvents
from app.modules.setups.types import (
    MarketContext,
    SetupCandidate,
    swept_side,
    trade_direction,
)
from app.modules.smc.types import (
    BreakKind,
    Direction,
    EngineEvent,
    EventType,
    LiquidityKind,
    LiquidityLevel,
    StructureBreak,
    Zone,
    ZoneKind,
    ZoneStatus,
)

MAX_PATTERN_BARS = 500
_REMEMBERED_FVGS = 200


@dataclass(frozen=True, slots=True)
class SweepMssFvgParams:
    max_pattern_bars: int = 10
    """從 Sweep 確認到型態成立（MSS 與 FVG 都出現）最多幾根 K 線。"""

    def __post_init__(self) -> None:
        if not 1 <= self.max_pattern_bars <= MAX_PATTERN_BARS:
            raise ValueError(f"max_pattern_bars 必須介於 1 與 {MAX_PATTERN_BARS}")


def _is_new_fvg(event: EngineEvent) -> bool:
    subject = event.subject
    is_new_zone = event.type is EventType.ZONE_CREATED and isinstance(subject, Zone)
    return is_new_zone and subject.kind is ZoneKind.FVG


def _directions_touched(context: MarketContext) -> list[Direction]:
    """這根 K 線確認了哪些方向的型態零件（Sweep、MSS 或 FVG）。"""
    touched: set[Direction] = set()
    for event in context.events:
        subject = event.subject
        if event.type is EventType.LIQUIDITY_SWEEP and isinstance(subject, LiquidityLevel):
            touched.update(d for d in Direction if swept_side(trade_direction(d)) is subject.side)
        elif isinstance(subject, StructureBreak) and subject.kind is BreakKind.MSS:
            touched.add(subject.direction)
        elif _is_new_fvg(event):
            touched.add(subject.direction)  # type: ignore[union-attr]
    return sorted(touched)


class SweepMssFvg(SetupModel):
    name = "sweep_mss_fvg"
    conditions = frozenset({"fvg_with_displacement", "swept_major_liquidity"})
    params_type = SweepMssFvgParams

    def __init__(self, definition: SetupDefinition) -> None:
        super().__init__(definition)
        self._recent = RecentEvents()
        self._fvgs: deque[Zone] = deque(maxlen=_REMEMBERED_FVGS)

    def on_bar(self, context: MarketContext) -> list[SetupCandidate]:
        self._recent.observe(context)
        self._fvgs.extend(
            event.subject for event in context.events if _is_new_fvg(event)  # type: ignore[misc]
        )
        found = [self._complete(context, direction) for direction in _directions_touched(context)]
        return [candidate for candidate in found if candidate is not None]

    def _complete(self, context: MarketContext, direction: Direction) -> SetupCandidate | None:
        trade = trade_direction(direction)
        earliest = context.index - self.params.max_pattern_bars
        sweep = self._recent.latest_sweep(swept_side(trade), since=earliest)
        if sweep is None:
            return None
        sweep_index, level = sweep
        shift = self._recent.latest_break(direction, (BreakKind.MSS,), since=sweep_index)
        gap = self._gap_after(context, direction, level)
        extreme = self._recent.extreme_since(trade, level.raided_at or context.now)
        if shift is None or gap is None or extreme is None:
            return None
        return SetupCandidate(
            direction=trade,
            # 以被掃的價位識別：同一次 Sweep 只產生一個 Setup（第一個完成型態的 FVG）
            anchor=f"sweep:{level.side.value}:{level.kind.value}:{level.time.isoformat()}",
            entry_low=gap.bottom,
            entry_high=gap.top,
            stop_anchor=extreme,
            conditions={
                "fvg_with_displacement": bool(gap.with_displacement),
                "swept_major_liquidity": level.kind is not LiquidityKind.SWING,
            },
            evidence=_evidence(level, shift[1], gap),
        )

    def _gap_after(
        self, context: MarketContext, direction: Direction, level: LiquidityLevel
    ) -> Zone | None:
        """Sweep 之後才形成、還沒被回測的最新一個同方向 FVG。"""
        for gap in reversed(self._fvgs):
            if level.raided_at is None or gap.created_at <= level.raided_at:
                return None  # 更早的 FVG 都在 Sweep 之前
            is_untouched = context.engine.zone(gap.id).status is ZoneStatus.ACTIVE
            if gap.direction is direction and is_untouched:
                return gap
        return None


def _evidence(level: LiquidityLevel, shift: StructureBreak, gap: Zone) -> dict[str, Any]:
    return {
        "sweep": {
            "label": level.label,
            "kind": level.kind.value,
            "price": level.price,
            "raided_at": level.raided_at.isoformat() if level.raided_at else None,
            "swept_at": level.swept_at.isoformat() if level.swept_at else None,
        },
        "mss": {
            "time": shift.time.isoformat(),
            "level": shift.level,
            "confirmed_at": shift.confirmed_at.isoformat(),
        },
        "fvg": {
            "time": gap.time.isoformat(),
            "top": gap.top,
            "bottom": gap.bottom,
            "created_at": gap.created_at.isoformat(),
        },
    }
