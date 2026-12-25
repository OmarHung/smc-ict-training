"""分析結果的摘要：把引擎目前的狀態整理成固定格式（給多時間框架整合與 API 使用）。

摘要只讀取引擎「到最後一根已處理的 K 線為止」的狀態，所以它描述的就是那個時刻已知的事。
「最近發生」的項目（Sweep、MSS、Displacement、FVG）以 K 線根數計算，由 `lookback` 決定多近才算。
"""

from collections import deque
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass
from datetime import datetime
from enum import Enum
from typing import Any, Literal, TypeVar

from app.modules.smc.config import PremiumDiscountConfig
from app.modules.smc.premium_discount import PriceZone, is_in_ote, price_zone, range_position
from app.modules.smc.types import (
    Bar,
    BreakKind,
    DealingRange,
    Direction,
    Displacement,
    EngineEvent,
    EventType,
    LiquidityLevel,
    LiquiditySide,
    Scope,
    StructureBreak,
    SwingKind,
    SwingLabel,
    SwingPoint,
    Zone,
    ZoneKind,
    ZoneStatus,
)

T = TypeVar("T")
SweepType = Literal["BSL", "SSL"]
_SWEEP_TYPE: dict[LiquiditySide, SweepType] = {
    LiquiditySide.BUY_SIDE: "BSL",
    LiquiditySide.SELL_SIDE: "SSL",
}
_CLOSED = (ZoneStatus.INVALIDATED, ZoneStatus.EXPIRED)
_RECENT_FVG_LIMIT = 50


@dataclass(frozen=True, slots=True)
class TimeframeSummary:
    as_of: datetime | None
    """摘要所描述的時刻：最後一根已處理 K 線的收盤時間。"""
    bias: Direction | None
    """外部結構的趨勢方向。"""
    internal_trend: Direction | None
    structure: str | None
    """外部結構最近的 Swing High 與 Swing Low 的標籤，例如 `HH_HL`、`LH_LL`。"""
    premium_discount: PriceZone | None
    """最後收盤價在 Dealing Range 的哪一半。"""
    range_position: float | None
    """最後收盤價在 Dealing Range 中的位置（0 = 低點、1 = 高點，可能超出）。"""
    in_ote: bool | None
    liquidity_sweep: bool
    sweep_type: SweepType | None
    """最近一次 Sweep 取走的是上方（BSL）還是下方（SSL）的流動性。"""
    mss: Direction | None
    displacement: Direction | None
    fvg: bool
    """最近建立、而且仍然有效（未失效、未過期）的 FVG。"""
    fvg_type: Direction | None
    active_sessions: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        """可以直接序列化成 JSON 的內容。"""
        return {key: _jsonable(value) for key, value in asdict(self).items()}


def _jsonable(value: Any) -> Any:
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, tuple):
        return list(value)
    return value


class RecentActivity:
    """記住各類結果最近一次出現在第幾根 K 線，供摘要判斷「最近有沒有發生」。"""

    def __init__(self) -> None:
        self.last_sweep: tuple[int, LiquiditySide] | None = None
        self.last_mss: tuple[int, Direction] | None = None
        self.last_displacement: tuple[int, Direction] | None = None
        self.recent_fvgs: deque[tuple[int, int]] = deque(maxlen=_RECENT_FVG_LIMIT)
        """(第幾根 K 線, 區域 id)，由舊到新。"""
        self.swing_labels: dict[tuple[Scope, SwingKind], SwingLabel | None] = {}

    def observe(self, index: int, events: Iterable[EngineEvent]) -> None:
        for event in events:
            subject = event.subject
            if isinstance(subject, SwingPoint):
                self.swing_labels[(subject.scope, subject.kind)] = subject.label
            elif isinstance(subject, StructureBreak):
                if subject.kind is BreakKind.MSS:
                    self.last_mss = (index, subject.direction)
            elif isinstance(subject, Displacement):
                self.last_displacement = (index, subject.direction)
            elif isinstance(subject, LiquidityLevel):
                if event.type is EventType.LIQUIDITY_SWEEP:
                    self.last_sweep = (index, subject.side)
            elif isinstance(subject, Zone):
                is_new_fvg = event.type is EventType.ZONE_CREATED and subject.kind is ZoneKind.FVG
                if is_new_fvg:
                    self.recent_fvgs.append((index, subject.id))


def _structure_label(activity: RecentActivity) -> str | None:
    high = activity.swing_labels.get((Scope.EXTERNAL, SwingKind.HIGH))
    low = activity.swing_labels.get((Scope.EXTERNAL, SwingKind.LOW))
    if high is None or low is None:
        return None  # 每一側至少要有兩個 Swing 才有標籤
    return f"{high.value}_{low.value}"


def _recent(seen: tuple[int, T] | None, current: int, lookback: int) -> T | None:
    """這根（含）往回 `lookback` 根之內發生的才算。"""
    if seen is None or current - seen[0] >= lookback:
        return None
    return seen[1]


def summarize(
    *,
    activity: RecentActivity,
    bars_processed: int,
    lookback: int,
    last_bar: Bar | None,
    bias: Direction | None,
    internal_trend: Direction | None,
    dealing_range: DealingRange | None,
    zone_by_id: Callable[[int], Zone],
    range_config: PremiumDiscountConfig,
    active_sessions: tuple[str, ...],
) -> TimeframeSummary:
    if lookback < 1:
        raise ValueError("lookback 必須 >= 1")
    current = bars_processed - 1

    sweep_side = _recent(activity.last_sweep, current, lookback)
    open_fvg = next(
        (
            zone
            for index, zone_id in reversed(activity.recent_fvgs)
            if current - index < lookback and (zone := zone_by_id(zone_id)).status not in _CLOSED
        ),
        None,
    )
    has_range = dealing_range is not None and last_bar is not None
    return TimeframeSummary(
        as_of=last_bar.close_time if last_bar else None,
        bias=bias,
        internal_trend=internal_trend,
        structure=_structure_label(activity),
        premium_discount=price_zone(dealing_range, last_bar.close) if has_range else None,
        range_position=range_position(dealing_range, last_bar.close) if has_range else None,
        in_ote=is_in_ote(dealing_range, last_bar.close, range_config) if has_range else None,
        liquidity_sweep=sweep_side is not None,
        sweep_type=_SWEEP_TYPE[sweep_side] if sweep_side is not None else None,
        mss=_recent(activity.last_mss, current, lookback),
        displacement=_recent(activity.last_displacement, current, lookback),
        fvg=open_fvg is not None,
        fvg_type=open_fvg.direction if open_fvg is not None else None,
        active_sessions=active_sessions,
    )
