"""Dealing Range、Premium / Discount 與 OTE。

**Dealing Range** 的來源可以設定（`PremiumDiscountConfig.source`）：

- `swing`：以「最近一個已確認的 Swing High」與「最近一個已確認的 Swing Low」為兩端
  （用內部或外部結構由 `scope` 決定）。
- `day` / `week` / `month`：剛結束的那一日 / 週 / 月的高低點。

兩種來源都只用已經確認的資料，所以價格可能已經離開區間（位置 > 1 或 < 0）——
那代表區間正在擴張，新的端點要等下一個 Swing（或下一個期間結束）才知道。

- **Equilibrium**：區間的中點。高於中點是 Premium，低於中點是 Discount。
- **OTE**（Optimal Trade Entry）：從走勢終點往回折返 `ote_min`–`ote_max`（預設 62%–79%）的區域。
  多方走勢（低點在前）的 OTE 在 Discount；空方走勢（高點在前）的 OTE 在 Premium。
"""

from enum import StrEnum

from app.modules.smc.config import PremiumDiscountConfig
from app.modules.smc.types import (
    Bar,
    DealingRange,
    Direction,
    EngineEvent,
    EventType,
    SwingKind,
    SwingPoint,
)
from app.modules.smc.windows import CompletedRange, WindowRange, period_window, zone_info


class PriceZone(StrEnum):
    PREMIUM = "premium"
    DISCOUNT = "discount"
    EQUILIBRIUM = "equilibrium"


def range_position(dealing_range: DealingRange, price: float) -> float:
    """價格在區間中的位置：0 = 低點、0.5 = Equilibrium、1 = 高點；可能超出 0–1。"""
    return (price - dealing_range.low) / dealing_range.size


def price_zone(dealing_range: DealingRange, price: float) -> PriceZone:
    if price > dealing_range.equilibrium:
        return PriceZone.PREMIUM
    if price < dealing_range.equilibrium:
        return PriceZone.DISCOUNT
    return PriceZone.EQUILIBRIUM


def ote_bounds(dealing_range: DealingRange, config: PremiumDiscountConfig) -> tuple[float, float]:
    """OTE 區域的 (上緣, 下緣)。"""
    shallow = dealing_range.size * config.ote_min
    deep = dealing_range.size * config.ote_max
    if dealing_range.direction is Direction.BULLISH:
        return dealing_range.high - shallow, dealing_range.high - deep
    return dealing_range.low + deep, dealing_range.low + shallow


def is_in_ote(dealing_range: DealingRange, price: float, config: PremiumDiscountConfig) -> bool:
    top, bottom = ote_bounds(dealing_range, config)
    return bottom <= price <= top


class DealingRangeTracker:
    def __init__(self, config: PremiumDiscountConfig) -> None:
        self._source = config.source
        self._scope = config.scope
        self._zone = zone_info(config.timezone)
        self._period = WindowRange()
        self._swings: dict[SwingKind, SwingPoint | None] = {
            SwingKind.HIGH: None,
            SwingKind.LOW: None,
        }
        self._current: DealingRange | None = None

    @property
    def current(self) -> DealingRange | None:
        return self._current

    def on_swing(self, swing: SwingPoint) -> EngineEvent | None:
        """納入一個剛確認的 Swing；區間因此改變時回傳事件。來源不是 Swing 時不做任何事。"""
        if self._source != "swing" or swing.scope.value != self._scope:
            return None
        self._swings[swing.kind] = swing
        high, low = self._swings[SwingKind.HIGH], self._swings[SwingKind.LOW]
        if high is None or low is None or high.price <= low.price:
            self._current = None  # 兩端還不齊，或低點不在高點之下：沒有有效的區間
            return None

        direction = Direction.BULLISH if low.time < high.time else Direction.BEARISH
        self._current = DealingRange(
            low=low.price,
            low_time=low.time,
            high=high.price,
            high_time=high.time,
            direction=direction,
            confirmed_at=swing.confirmed_at,
        )
        return EngineEvent(EventType.DEALING_RANGE, swing.confirmed_at, self._current)

    def on_bar(self, bar: Bar) -> EngineEvent | None:
        """來源是日 / 週 / 月時：期間結束就以它的高低點作為新的區間。"""
        if self._source == "swing":
            return None
        window = period_window(self._source, bar.open_time, self._zone)
        event: EngineEvent | None = None
        for completed in self._period.update(bar, window):
            event = self._from_period(completed)
        return event

    def _from_period(self, completed: CompletedRange) -> EngineEvent | None:
        if completed.high <= completed.low:
            self._current = None
            return None
        if completed.low_time != completed.high_time:
            is_bullish = completed.low_time < completed.high_time
        else:
            # 高低點在同一根 K 線：先後順序無從得知，以期間的收盤相對開盤為準
            is_bullish = completed.close >= completed.open
        self._current = DealingRange(
            low=completed.low,
            low_time=completed.low_time,
            high=completed.high,
            high_time=completed.high_time,
            direction=Direction.BULLISH if is_bullish else Direction.BEARISH,
            confirmed_at=completed.confirmed_at,
        )
        return EngineEvent(EventType.DEALING_RANGE, completed.confirmed_at, self._current)
