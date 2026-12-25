"""價格區域（FVG、Order Block 及其反轉型態）的生命週期管理。

    ACTIVE ──價格回到區域內──▶ MITIGATED ──越過區域另一側──▶ INVALIDATED
       └──────────────────越過區域另一側──────────────────────▲
    INVALIDATED 之後可依設定反轉成反方向的區域（Inverse FVG、Breaker）。
    ACTIVE / MITIGATED 超過有效期（`max_age_bars`）──▶ EXPIRED（不再更新，也不會反轉）

- 多方區域是支撐：價格由上方回落進入。空方區域是壓力：價格由下方反彈進入。
- `fill_ratio` 是價格深入區域的最大比例，只增不減；第一次到達 100% 的時間記在 `filled_at`。
- 區域在建立它的那根 K 線收盤時才存在，所以只會被「之後」的 K 線影響。
- 每個狀態變化都記錄發生時間，任何時刻的狀態都可以重建，不需要也不會回頭修改歷史。

尚未失效的區域依價位放在 heap 裡，每根 K 線只處理價格實際碰到的區域，
所以遠離現價的大量舊區域不會拖慢運算。
"""

import heapq
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime

from app.modules.smc.config import BreakConfirmation, FvgMitigation
from app.modules.smc.types import (
    Bar,
    BreakKind,
    Direction,
    EngineEvent,
    EventType,
    Scope,
    Zone,
    ZoneKind,
    ZoneStatus,
)

_MITIGATION_DEPTH: Mapping[FvgMitigation, float] = {"touch": 0.0, "midpoint": 0.5, "full": 1.0}


@dataclass(frozen=True, slots=True)
class ZoneRules:
    mitigation: FvgMitigation = "touch"
    invalidation: BreakConfirmation = "close"
    flips_to: ZoneKind | None = None
    """失效後轉成哪一種反方向的區域；None 表示不轉換。"""
    max_age_bars: int | None = None
    """建立之後經過幾根 K 線仍未失效就過期；None 表示不會過期。"""


def _penetration(zone: Zone, bar: Bar) -> float | None:
    """這根 K 線深入區域的比例；完全沒有碰到時為 None。"""
    if zone.direction is Direction.BULLISH:
        if bar.low > zone.top:
            return None
        depth = zone.top - bar.low
    else:
        if bar.high < zone.bottom:
            return None
        depth = bar.high - zone.bottom
    if zone.size <= 0:
        return 1.0
    return min(max(depth / zone.size, 0.0), 1.0)


def _is_invalidated(zone: Zone, bar: Bar, mode: BreakConfirmation) -> bool:
    if zone.direction is Direction.BULLISH:
        return (bar.close if mode == "close" else bar.low) < zone.bottom
    return (bar.close if mode == "close" else bar.high) > zone.top


class ZoneBook:
    def __init__(self, rules: Mapping[ZoneKind, ZoneRules]) -> None:
        self._rules = dict(rules)
        self._zones: dict[int, Zone] = {}
        self._next_id = 1
        # 多方區域依上緣由高到低、空方區域依下緣由低到高；只放尚未失效的區域
        self._bullish_heap: list[tuple[float, int]] = []
        self._bearish_heap: list[tuple[float, int]] = []
        # 有效期：(到期時已處理的 K 線數, 區域 id)
        self._expiry_heap: list[tuple[int, int]] = []
        self._bars_seen = 0

    def zones(self) -> list[Zone]:
        """所有區域（含已失效的），依建立順序。"""
        return [self._zones[zone_id] for zone_id in sorted(self._zones)]

    def open_zones(self) -> list[Zone]:
        """仍然有效（尚未失效、也還沒過期）的區域。"""
        closed = (ZoneStatus.INVALIDATED, ZoneStatus.EXPIRED)
        return [zone for zone in self.zones() if zone.status not in closed]

    def get(self, zone_id: int) -> Zone:
        return self._zones[zone_id]

    def add(
        self,
        kind: ZoneKind,
        direction: Direction,
        top: float,
        bottom: float,
        *,
        time: datetime,
        created_at: datetime,
        origin_zone_id: int | None = None,
        scope: Scope | None = None,
        break_kind: BreakKind | None = None,
        with_displacement: bool | None = None,
        with_fvg: bool | None = None,
    ) -> EngineEvent:
        if top < bottom:
            raise ValueError("區域的上緣不可低於下緣")
        zone = Zone(
            id=self._next_id,
            kind=kind,
            direction=direction,
            top=top,
            bottom=bottom,
            time=time,
            created_at=created_at,
            origin_zone_id=origin_zone_id,
            scope=scope,
            break_kind=break_kind,
            with_displacement=with_displacement,
            with_fvg=with_fvg,
        )
        self._next_id += 1
        self._zones[zone.id] = zone
        self._push(zone)
        max_age = self._rules[kind].max_age_bars
        if max_age is not None:
            heapq.heappush(self._expiry_heap, (self._bars_seen + max_age, zone.id))
        return EngineEvent(EventType.ZONE_CREATED, created_at, zone)

    def _push(self, zone: Zone) -> None:
        if zone.direction is Direction.BULLISH:
            heapq.heappush(self._bullish_heap, (-zone.top, zone.id))
        else:
            heapq.heappush(self._bearish_heap, (zone.bottom, zone.id))

    def _touched_ids(self, bar: Bar) -> list[int]:
        touched: list[int] = []
        while self._bullish_heap and -self._bullish_heap[0][0] >= bar.low:
            touched.append(heapq.heappop(self._bullish_heap)[1])
        while self._bearish_heap and self._bearish_heap[0][0] <= bar.high:
            touched.append(heapq.heappop(self._bearish_heap)[1])
        return sorted(touched)

    def update(self, bar: Bar) -> list[EngineEvent]:
        """以一根已收盤的 K 線更新所有被碰到的區域，回傳狀態變化。"""
        self._bars_seen += 1
        events: list[EngineEvent] = []
        flipped: list[Zone] = []
        for zone_id in self._touched_ids(bar):
            zone = self._zones[zone_id]
            if zone.status is ZoneStatus.EXPIRED:
                continue  # 已過期：不再更新，也不放回去
            if zone.created_at > bar.open_time:
                self._push(zone)  # 這根 K 線收盤時才建立，還不能被它影響
                continue
            updated, zone_events = self._apply(zone, bar)
            self._zones[zone_id] = updated
            events.extend(zone_events)
            if updated.status is ZoneStatus.INVALIDATED:
                flipped.append(updated)
            else:
                self._push(updated)

        for zone in flipped:
            flips_to = self._rules[zone.kind].flips_to
            if flips_to is not None:
                events.append(
                    self.add(
                        flips_to,
                        zone.direction.opposite,
                        zone.top,
                        zone.bottom,
                        time=zone.time,
                        created_at=bar.close_time,
                        origin_zone_id=zone.id,
                        scope=zone.scope,
                    )
                )
        events.extend(self._expire_due(bar))
        return events

    def _expire_due(self, bar: Bar) -> list[EngineEvent]:
        """有效期到了、仍未失效的區域：這根 K 線對它的影響照算，收盤時過期。"""
        events: list[EngineEvent] = []
        while self._expiry_heap and self._expiry_heap[0][0] <= self._bars_seen:
            zone = self._zones[heapq.heappop(self._expiry_heap)[1]]
            if zone.status is ZoneStatus.INVALIDATED:
                continue
            expired = replace(zone, status=ZoneStatus.EXPIRED, expired_at=bar.close_time)
            self._zones[zone.id] = expired
            events.append(EngineEvent(EventType.ZONE_EXPIRED, bar.close_time, expired))
        return events

    def _apply(self, zone: Zone, bar: Bar) -> tuple[Zone, list[EngineEvent]]:
        rules = self._rules[zone.kind]
        events: list[EngineEvent] = []
        penetration = _penetration(zone, bar)
        if penetration is None:
            return zone, events

        updated = replace(zone, fill_ratio=max(zone.fill_ratio, penetration))
        reached = penetration >= _MITIGATION_DEPTH[rules.mitigation]
        if updated.mitigated_at is None and reached:
            updated = replace(updated, status=ZoneStatus.MITIGATED, mitigated_at=bar.close_time)
            events.append(EngineEvent(EventType.ZONE_MITIGATED, bar.close_time, updated))
        if updated.filled_at is None and penetration >= 1.0:
            updated = replace(updated, filled_at=bar.close_time)

        if _is_invalidated(updated, bar, rules.invalidation):
            updated = replace(updated, status=ZoneStatus.INVALIDATED, invalidated_at=bar.close_time)
            events.append(EngineEvent(EventType.ZONE_INVALIDATED, bar.close_time, updated))
        return updated, events
