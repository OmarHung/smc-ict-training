"""以價格區域（Order Block、Breaker）為進場區域的模型共用的小工具。"""

from dataclasses import dataclass
from typing import Any

from app.core.trading import TradeDirection
from app.modules.setups.recent import RecentEvents
from app.modules.setups.types import MarketContext, swept_side
from app.modules.smc.types import EventType, Zone, ZoneKind

MAX_LOOKBACK = 500


@dataclass(frozen=True, slots=True)
class ZoneRetestParams:
    sweep_lookback: int = 20
    """`after_sweep` 條件：區域成立的那根 K 線（含）往回幾根之內，有沒有掃過反方向的流動性。"""

    def __post_init__(self) -> None:
        if not 1 <= self.sweep_lookback <= MAX_LOOKBACK:
            raise ValueError(f"sweep_lookback 必須介於 1 與 {MAX_LOOKBACK}")


def created_zones(context: MarketContext, kind: ZoneKind) -> list[Zone]:
    """這根 K 線確認建立的、指定種類的價格區域。"""
    return [
        event.subject
        for event in context.events
        if event.type is EventType.ZONE_CREATED
        and isinstance(event.subject, Zone)
        and event.subject.kind is kind
    ]


def swept_recently(
    recent: RecentEvents, context: MarketContext, direction: TradeDirection, lookback: int
) -> bool:
    """這根 K 線（含）往回 `lookback` 根之內，有沒有掃過這個方向進場前該掃的流動性。"""
    since = context.index - lookback + 1
    return recent.latest_sweep(swept_side(direction), since=since) is not None


def zone_evidence(zone: Zone) -> dict[str, Any]:
    return {
        "kind": zone.kind.value,
        "time": zone.time.isoformat(),
        "top": zone.top,
        "bottom": zone.bottom,
        "created_at": zone.created_at.isoformat(),
        "scope": zone.scope.value if zone.scope else None,
        "break_kind": zone.break_kind.value if zone.break_kind else None,
    }
