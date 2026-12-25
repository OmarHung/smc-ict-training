"""OTE Entry（Optimal Trade Entry）。

核心型態：規則引擎確認了一個新的 Dealing Range（最近一段走勢的高低點）。
多方走勢（低點在前、高點在後）→ 等價格折返到 OTE 區域做多；空方走勢相反。
確認區間端點的那個 Swing 被確認時，型態成立。

- 進場區域：OTE（從走勢終點往回折返 `ote_min`–`ote_max`，由規則設定決定，預設 62%–79%）。
- 停損依據：走勢的起點（多方走勢的低點、空方走勢的高點）。
- 結構目標：走勢的終點，可用 `target_extension` 再往外延伸。
"""

import math
from dataclasses import dataclass

from app.core.trading import TradeDirection
from app.modules.setups.definition import SetupDefinition
from app.modules.setups.models.base import SetupModel
from app.modules.setups.recent import RecentEvents
from app.modules.setups.types import MarketContext, SetupCandidate, trade_direction
from app.modules.smc.premium_discount import ote_bounds
from app.modules.smc.types import DealingRange, EventType

MAX_EXTENSION = 10.0


@dataclass(frozen=True, slots=True)
class OteParams:
    target_extension: float = 0.0
    """結構目標在走勢終點之外再延伸「區間大小的幾倍」；0 表示就是走勢終點。"""

    def __post_init__(self) -> None:
        is_valid = math.isfinite(self.target_extension) and self.target_extension >= 0
        if not is_valid or self.target_extension > MAX_EXTENSION:
            raise ValueError(f"target_extension 必須介於 0 與 {MAX_EXTENSION:g}")


class OteEntry(SetupModel):
    name = "ote_entry"
    conditions = frozenset({"leg_with_displacement", "leg_broke_structure"})
    has_structure_target = True
    params_type = OteParams

    def __init__(self, definition: SetupDefinition) -> None:
        super().__init__(definition)
        self._recent = RecentEvents()

    def on_bar(self, context: MarketContext) -> list[SetupCandidate]:
        self._recent.observe(context)
        ranges = [
            event.subject
            for event in context.events
            if event.type is EventType.DEALING_RANGE and isinstance(event.subject, DealingRange)
        ]
        # 同一根 K 線確認了不只一個 Swing 時，只有最後一個區間是目前的區間
        return [self._candidate(context, ranges[-1])] if ranges else []

    def _candidate(self, context: MarketContext, leg: DealingRange) -> SetupCandidate:
        direction = trade_direction(leg.direction)
        is_long = direction is TradeDirection.LONG
        top, bottom = ote_bounds(leg, context.engine.config.premium_discount)
        start, end = sorted((leg.low_time, leg.high_time))
        extension = leg.size * self.params.target_extension
        return SetupCandidate(
            direction=direction,
            anchor=f"range:{leg.low_time.isoformat()}:{leg.high_time.isoformat()}",
            entry_low=bottom,
            entry_high=top,
            stop_anchor=leg.low if is_long else leg.high,
            target=leg.high + extension if is_long else leg.low - extension,
            conditions={
                "leg_with_displacement": self._recent.has_displacement(
                    leg.direction, start=start, end=end
                ),
                "leg_broke_structure": self._recent.has_break(leg.direction, start=start, end=end),
            },
            evidence={
                "dealing_range": {
                    "low": leg.low,
                    "low_time": leg.low_time.isoformat(),
                    "high": leg.high,
                    "high_time": leg.high_time.isoformat(),
                    "direction": leg.direction.value,
                    "confirmed_at": leg.confirmed_at.isoformat(),
                }
            },
        )
