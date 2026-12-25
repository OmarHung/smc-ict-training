"""流動性價位，以及價格取走流動性的事件。

價位來源：
- Swing High / Low → 高點上方是 Buy-side Liquidity（BSL）、低點下方是 Sell-side Liquidity（SSL）。
- Equal Highs / Lows：新的 Swing 與既有價位的差距在容許範圍內。
- 前一日 / 週 / 月的高低點（PDH / PDL、PWH / PWL、PMH / PML）。
- 交易時段的高低點。

**Raid 與 Sweep 是不同的事件：**
- **Raid**：價格越過價位（影線越過就算），流動性被取走。
- **Sweep**：Raid 之後，在 `reclaim_window` 根 K 線內收盤回到價位之內（掃單後收回）。
  只越過、沒有收回的是 Raid 而不是 Sweep。

Sweep 的條件可以調整（`LiquidityConfig`）：碰到就算或必須越過（`raid_on_touch`）、
是否必須收回（`sweep_requires_reclaim`）、是否接受當根影線就收回（`allow_wick_sweep`）、
是否還要等反方向的 MSS（`sweep_requires_mss`，Sweep 的確認時間會是 MSS 的時間）。

價位在建立它的那根 K 線收盤後才存在，只會被之後的 K 線取走；每個價位只會被取走一次。
"""

import bisect
import heapq
from dataclasses import replace
from datetime import datetime

from app.modules.smc.config import LiquidityConfig
from app.modules.smc.types import (
    Bar,
    Direction,
    EngineEvent,
    EventType,
    LiquidityKind,
    LiquidityLevel,
    LiquiditySide,
    LiquidityStatus,
    Scope,
    SwingKind,
    SwingPoint,
)
from app.modules.smc.windows import Period, WindowRange, period_window, zone_info

_SIDE_OF_SWING = {SwingKind.HIGH: LiquiditySide.BUY_SIDE, SwingKind.LOW: LiquiditySide.SELL_SIDE}
_EQUAL_LABEL = {LiquiditySide.BUY_SIDE: "EQH", LiquiditySide.SELL_SIDE: "EQL"}
# 可以與新的 Swing 組成 Equal Highs / Lows 的價位種類
_EQUAL_SOURCES = (LiquidityKind.SWING, LiquidityKind.EQUAL)
# 依價格排序的（價格, 價位 id）
PricedIds = list[tuple[float, int]]
# 取走上方流動性之後的反轉是向下的 MSS；取走下方流動性之後是向上的 MSS
_SIDE_CONFIRMED_BY = {
    Direction.BEARISH: LiquiditySide.BUY_SIDE,
    Direction.BULLISH: LiquiditySide.SELL_SIDE,
}


def _within(sources: PricedIds, price: float, tolerance: float) -> PricedIds:
    """`sources`（依價格排序）之中，與 `price` 的差距不超過 `tolerance` 的項目。

    從 `price` 的位置往兩邊走，遇到第一個超出範圍的就停——離得更遠的只會差得更多。
    """
    start = bisect.bisect_left(sources, price, key=lambda item: item[0])
    found: PricedIds = []
    index = start - 1
    while index >= 0 and abs(sources[index][0] - price) <= tolerance:
        found.append(sources[index])
        index -= 1
    index = start
    while index < len(sources) and abs(sources[index][0] - price) <= tolerance:
        found.append(sources[index])
        index += 1
    return found


def _is_reclaimed(level: LiquidityLevel, bar: Bar) -> bool:
    if level.side is LiquiditySide.BUY_SIDE:
        return bar.close < level.price
    return bar.close > level.price


class LiquidityBook:
    def __init__(self, config: LiquidityConfig) -> None:
        self._config = config
        self._levels: dict[int, LiquidityLevel] = {}
        self._next_id = 1
        # 尚未被取走的價位：BSL 由低到高、SSL 由高到低，離現價最近的在最前面
        self._buy_heap: list[tuple[float, int]] = []
        self._sell_heap: list[tuple[float, int]] = []
        # 尚未被取走的 Swing / Equal 價位，依（方向、層級）分開並依價格排序。
        # 找 Equal 的對象時只需要看價格相近的幾個，不必每次掃過歷來所有的價位。
        self._equal_sources: dict[tuple[LiquiditySide, Scope], PricedIds] = {}
        # 已被越過、還在收回期限內的價位：id → 剩餘可收回的 K 線數
        self._awaiting_reclaim: dict[int, int] = {}
        # 已收回、還在等反方向 MSS 的價位：id → 剩餘的 K 線數
        self._awaiting_shift: dict[int, int] = {}
        self._last_raid: dict[LiquiditySide, datetime | None] = {
            LiquiditySide.BUY_SIDE: None,
            LiquiditySide.SELL_SIDE: None,
        }

    def levels(self) -> list[LiquidityLevel]:
        return [self._levels[level_id] for level_id in sorted(self._levels)]

    def intact_levels(self) -> list[LiquidityLevel]:
        return [level for level in self.levels() if level.status is LiquidityStatus.INTACT]

    def nearest_intact(self, side: LiquiditySide) -> LiquidityLevel | None:
        """這一側離現價最近、尚未被取走的價位（上方取最低的、下方取最高的）；沒有則為 None。"""
        heap = self._buy_heap if side is LiquiditySide.BUY_SIDE else self._sell_heap
        return self._levels[heap[0][1]] if heap else None

    def last_raid_time(self, side: LiquiditySide) -> datetime | None:
        """這一側的流動性最近一次被取走（Raid 或 Sweep）的時間。"""
        return self._last_raid[side]

    # ---- 建立價位 ----
    def add_level(
        self,
        side: LiquiditySide,
        kind: LiquidityKind,
        price: float,
        *,
        time: datetime,
        created_at: datetime,
        label: str = "",
        touches: int = 1,
        scope: Scope | None = None,
        band: float = 0.0,
    ) -> EngineEvent:
        level = LiquidityLevel(
            id=self._next_id,
            side=side,
            kind=kind,
            price=price,
            time=time,
            created_at=created_at,
            label=label,
            touches=touches,
            scope=scope,
            band=band,
        )
        self._next_id += 1
        self._levels[level.id] = level
        if side is LiquiditySide.BUY_SIDE:
            heapq.heappush(self._buy_heap, (price, level.id))
        else:
            heapq.heappush(self._sell_heap, (-price, level.id))
        if scope is not None and kind in _EQUAL_SOURCES:
            bisect.insort(self._equal_sources.setdefault((side, scope), []), (price, level.id))
        return EngineEvent(EventType.LIQUIDITY_CREATED, created_at, level)

    def add_swing(self, swing: SwingPoint, atr: float | None) -> list[EngineEvent]:
        """把剛確認的 Swing 登記為流動性價位；與同層級的既有價位夠接近時，另外建立 Equal 價位。"""
        side = _SIDE_OF_SWING[swing.kind]
        match = self._closest_equal(side, swing.scope, swing.price, atr)
        events = [
            self.add_level(
                side,
                LiquidityKind.SWING,
                swing.price,
                time=swing.time,
                created_at=swing.confirmed_at,
                label=swing.label.value if swing.label else "",
                scope=swing.scope,
            )
        ]
        if match is not None:
            touches = match.touches + 1
            # 價位取最外側（要越過它才算取走整組）；寬度涵蓋所有組成的 Swing
            if side is LiquiditySide.BUY_SIDE:
                price = max(match.price, swing.price)
                band = price - min(match.lower, swing.price)
            else:
                price = min(match.price, swing.price)
                band = max(match.upper, swing.price) - price
            events.append(
                self.add_level(
                    side,
                    LiquidityKind.EQUAL,
                    price,
                    time=match.time,
                    created_at=swing.confirmed_at,
                    label=f"{_EQUAL_LABEL[side]}×{touches}",
                    touches=touches,
                    scope=swing.scope,
                    band=band,
                )
            )
        return events

    def _closest_equal(
        self, side: LiquiditySide, scope: Scope, price: float, atr: float | None
    ) -> LiquidityLevel | None:
        """容許範圍內、同層級、尚未被取走的 Swing / Equal 價位中，觸碰次數最多且最接近的一個。

        只比對同一層級：外部 Swing 一定也是內部 Swing，同一個高點會以兩個層級各登記一次，
        那不是 Equal Highs。
        """
        if atr is None or atr <= 0 or self._config.equal_tolerance_atr <= 0:
            return None
        tolerance = self._config.equal_tolerance_atr * atr
        nearby = _within(self._equal_sources.get((side, scope), []), price, tolerance)
        if not nearby:
            return None
        # 觸碰次數最多 → 最接近 → 最早建立（id 最小）
        _, best_id = max(
            nearby,
            key=lambda item: (self._levels[item[1]].touches, -abs(item[0] - price), -item[1]),
        )
        return self._levels[best_id]

    # ---- 取走流動性 ----
    def update(self, bar: Bar) -> list[EngineEvent]:
        self._age_shift_waits()
        events = self._check_reclaims(bar)
        for level_id in self._reached_ids(bar):
            level = self._levels[level_id]
            if level.created_at > bar.open_time or not self._is_taken(level, bar):
                self._requeue(level)  # 還不存在，或只是剛好碰到價位而沒有越過
                continue
            events.extend(self._raid(level, bar))
        return events

    def on_mss(self, direction: Direction, bar: Bar) -> list[EngineEvent]:
        """這根 K 線出現了 MSS：確認「已收回、正在等反方向 MSS」的 Sweep。"""
        side = _SIDE_CONFIRMED_BY[direction]
        waiting = [
            level_id
            for level_id in sorted(self._awaiting_shift)
            if self._levels[level_id].side is side
        ]
        events: list[EngineEvent] = []
        for level_id in waiting:
            del self._awaiting_shift[level_id]
            events.append(self._sweep(self._levels[level_id], bar))
        return events

    def _is_taken(self, level: LiquidityLevel, bar: Bar) -> bool:
        if level.side is LiquiditySide.BUY_SIDE:
            reached_by = bar.high - level.price
        else:
            reached_by = level.price - bar.low
        return reached_by >= 0 if self._config.raid_on_touch else reached_by > 0

    def _reached_ids(self, bar: Bar) -> list[int]:
        reached: list[int] = []
        while self._buy_heap and self._buy_heap[0][0] <= bar.high:
            reached.append(heapq.heappop(self._buy_heap)[1])
        while self._sell_heap and -self._sell_heap[0][0] >= bar.low:
            reached.append(heapq.heappop(self._sell_heap)[1])
        return sorted(reached)

    def _requeue(self, level: LiquidityLevel) -> None:
        if level.side is LiquiditySide.BUY_SIDE:
            heapq.heappush(self._buy_heap, (level.price, level.id))
        else:
            heapq.heappush(self._sell_heap, (-level.price, level.id))

    def _raid(self, level: LiquidityLevel, bar: Bar) -> list[EngineEvent]:
        raided = replace(level, status=LiquidityStatus.RAIDED, raided_at=bar.close_time)
        self._levels[level.id] = raided
        self._forget_equal_source(level)
        self._last_raid[level.side] = bar.close_time
        events = [EngineEvent(EventType.LIQUIDITY_RAID, bar.close_time, raided)]

        config = self._config
        if not config.sweep_requires_reclaim:
            events.extend(self._reclaimed(raided, bar))
        elif _is_reclaimed(raided, bar):
            # 當根影線越過就收回：不接受單純影線時，這個價位之後也不會再成為 Sweep
            if config.allow_wick_sweep:
                events.extend(self._reclaimed(raided, bar))
        elif config.reclaim_window > 1:
            self._awaiting_reclaim[level.id] = config.reclaim_window - 1
        return events

    def _forget_equal_source(self, level: LiquidityLevel) -> None:
        """被取走的價位不能再與新的 Swing 組成 Equal。"""
        if level.scope is None or level.kind not in _EQUAL_SOURCES:
            return
        sources = self._equal_sources[(level.side, level.scope)]
        del sources[bisect.bisect_left(sources, (level.price, level.id))]

    def _reclaimed(self, level: LiquidityLevel, bar: Bar) -> list[EngineEvent]:
        """收回的條件已成立：直接算 Sweep，或開始等待反方向的 MSS。"""
        if self._config.sweep_requires_mss:
            self._awaiting_shift[level.id] = self._config.sweep_mss_window
            return []
        return [self._sweep(level, bar)]

    def _sweep(self, level: LiquidityLevel, bar: Bar) -> EngineEvent:
        swept = replace(level, status=LiquidityStatus.SWEPT, swept_at=bar.close_time)
        self._levels[level.id] = swept
        return EngineEvent(EventType.LIQUIDITY_SWEEP, bar.close_time, swept)

    def _check_reclaims(self, bar: Bar) -> list[EngineEvent]:
        """先前被越過、還在期限內的價位：這根 K 線收回了就算收回，期限用完就維持 Raid。"""
        events: list[EngineEvent] = []
        for level_id in sorted(self._awaiting_reclaim):
            level = self._levels[level_id]
            if _is_reclaimed(level, bar):
                del self._awaiting_reclaim[level_id]
                events.extend(self._reclaimed(level, bar))
                continue
            self._awaiting_reclaim[level_id] -= 1
            if self._awaiting_reclaim[level_id] <= 0:
                del self._awaiting_reclaim[level_id]
        return events

    def _age_shift_waits(self) -> None:
        """新的一根 K 線開始：等待 MSS 的期限各少一根，用完的維持 Raid。"""
        for level_id in list(self._awaiting_shift):
            self._awaiting_shift[level_id] -= 1
            if self._awaiting_shift[level_id] <= 0:
                del self._awaiting_shift[level_id]


# ---- 前一日 / 週 / 月的高低點 ----
_PERIODS: dict[LiquidityKind, tuple[Period, tuple[str, str]]] = {
    LiquidityKind.PREVIOUS_DAY: ("day", ("PDH", "PDL")),
    LiquidityKind.PREVIOUS_WEEK: ("week", ("PWH", "PWL")),
    LiquidityKind.PREVIOUS_MONTH: ("month", ("PMH", "PML")),
}


class PeriodLevels:
    """追蹤進行中的日 / 週 / 月；期間結束時把它的高低點登記成流動性價位。

    價位的建立時間是期間的結尾，所以下一個期間的第一根 K 線就可以（也才可以）取走它。
    資料不是從期間開頭就有的期間（例如資料從月中開始的那個月）不會被登記。
    """

    def __init__(self, config: LiquidityConfig) -> None:
        self._zone = zone_info(config.period_timezone)
        enabled = {
            LiquidityKind.PREVIOUS_DAY: config.track_previous_day,
            LiquidityKind.PREVIOUS_WEEK: config.track_previous_week,
            LiquidityKind.PREVIOUS_MONTH: config.track_previous_month,
        }
        self._ranges = {kind: WindowRange() for kind, is_enabled in enabled.items() if is_enabled}

    def update(self, bar: Bar, book: LiquidityBook) -> list[EngineEvent]:
        events: list[EngineEvent] = []
        for kind, tracker in self._ranges.items():
            period, labels = _PERIODS[kind]
            window = period_window(period, bar.open_time, self._zone)
            for completed in tracker.update(bar, window):
                events.extend(
                    add_range_levels(
                        book,
                        kind,
                        high=completed.high,
                        low=completed.low,
                        start=completed.start,
                        confirmed_at=completed.confirmed_at,
                        labels=labels,
                    )
                )
        return events


def add_range_levels(
    book: LiquidityBook,
    kind: LiquidityKind,
    *,
    high: float,
    low: float,
    start: datetime,
    confirmed_at: datetime,
    labels: tuple[str, str],
) -> list[EngineEvent]:
    """把一段時間的高低點登記成一組流動性價位（高點在上方、低點在下方）。"""
    high_label, low_label = labels
    return [
        book.add_level(
            LiquiditySide.BUY_SIDE,
            kind,
            high,
            time=start,
            created_at=confirmed_at,
            label=high_label,
        ),
        book.add_level(
            LiquiditySide.SELL_SIDE,
            kind,
            low,
            time=start,
            created_at=confirmed_at,
            label=low_label,
        ),
    ]
