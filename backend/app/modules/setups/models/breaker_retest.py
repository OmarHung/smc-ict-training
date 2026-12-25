"""Breaker Block Retest。

核心型態：一個 Order Block 被收盤價穿越而失效，規則引擎把它轉成反方向的 Breaker Block。
失效確認的那根 K 線收盤時，型態成立；之後等價格回到 Breaker。

- 進場區域：Breaker 的範圍（就是原本那個 Order Block 的範圍）。
- 停損依據：Breaker 的另一側。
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
from app.modules.smc.types import Scope, Zone, ZoneKind


class BreakerRetest(SetupModel):
    name = "breaker_retest"
    conditions = frozenset({"breaker_external", "after_sweep"})
    params_type = ZoneRetestParams

    def __init__(self, definition: SetupDefinition) -> None:
        super().__init__(definition)
        self._recent = RecentEvents()

    def on_bar(self, context: MarketContext) -> list[SetupCandidate]:
        self._recent.observe(context)
        return [self._candidate(context, zone) for zone in created_zones(context, ZoneKind.BREAKER)]

    def _candidate(self, context: MarketContext, zone: Zone) -> SetupCandidate:
        direction = trade_direction(zone.direction)
        lookback = self.params.sweep_lookback
        return SetupCandidate(
            direction=direction,
            anchor=f"breaker:{zone.time.isoformat()}",
            entry_low=zone.bottom,
            entry_high=zone.top,
            stop_anchor=zone.invalidation_price,
            conditions={
                "breaker_external": zone.scope is Scope.EXTERNAL,
                "after_sweep": swept_recently(self._recent, context, direction, lookback),
            },
            evidence={"breaker": {**zone_evidence(zone), "origin_zone_id": zone.origin_zone_id}},
        )
