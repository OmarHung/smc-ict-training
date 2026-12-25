"""Order Block Retest。

核心型態：規則引擎確認了一個 Order Block（結構突破之前最後一根反向 K 線）。
突破確認的那根 K 線收盤時，型態成立；之後等價格回到 Order Block。

- 進場區域：Order Block 的範圍。
- 停損依據：Order Block 的另一側（多方區域的下緣、空方區域的上緣）。
- 結構目標：無。
"""

from app.modules.setups.definition import SetupDefinition
from app.modules.setups.models.base import SetupModel
from app.modules.setups.models.zones import (
    ZoneRetestParams,
    created_zones,
    swept_recently,
    zone_evidence,
)
from app.modules.setups.recent import RecentEvents
from app.modules.setups.types import MarketContext, SetupCandidate, trade_direction
from app.modules.smc.types import BreakKind, Scope, Zone, ZoneKind


class OrderBlockRetest(SetupModel):
    name = "order_block_retest"
    conditions = frozenset(
        {"ob_with_displacement", "ob_with_fvg", "ob_from_choch", "ob_external", "after_sweep"}
    )
    params_type = ZoneRetestParams

    def __init__(self, definition: SetupDefinition) -> None:
        super().__init__(definition)
        self._recent = RecentEvents()

    def on_bar(self, context: MarketContext) -> list[SetupCandidate]:
        self._recent.observe(context)
        return [
            self._candidate(context, zone) for zone in created_zones(context, ZoneKind.ORDER_BLOCK)
        ]

    def _candidate(self, context: MarketContext, zone: Zone) -> SetupCandidate:
        direction = trade_direction(zone.direction)
        lookback = self.params.sweep_lookback
        return SetupCandidate(
            direction=direction,
            anchor=f"ob:{zone.time.isoformat()}",
            entry_low=zone.bottom,
            entry_high=zone.top,
            stop_anchor=zone.invalidation_price,
            conditions={
                "ob_with_displacement": bool(zone.with_displacement),
                "ob_with_fvg": bool(zone.with_fvg),
                "ob_from_choch": zone.break_kind is BreakKind.CHOCH,
                "ob_external": zone.scope is Scope.EXTERNAL,
                "after_sweep": swept_recently(self._recent, context, direction, lookback),
            },
            evidence={"order_block": zone_evidence(zone)},
        )
