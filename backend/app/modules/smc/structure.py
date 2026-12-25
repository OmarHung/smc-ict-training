"""市場結構追蹤：BOS、CHoCH、MSS（遞增式）。

三者是不同的概念，判定條件各自獨立：

- **BOS**（Break of Structure）：順著目前趨勢方向，突破參考的 Swing。趨勢延續。
  尚未有趨勢時的第一次突破也記為 BOS（`trend_before` 為 None），它建立了初始趨勢。
- **CHoCH**（Change of Character）：逆著目前趨勢方向，突破參考的 Swing。趨勢性質改變。
- **MSS**（Market Structure Shift）：一次 CHoCH，而且突破時伴隨同方向的 Displacement
  （可另外要求突破前先掃過反方向的流動性）。MSS 會與對應的 CHoCH 一起回報，是另一筆獨立的結果。

參考價位的選擇（`choch_reference`）：

- `last_swing`：兩側都以「最近一個已確認的 Swing」為參考。
- `protected`：
  - 順勢側：以「最近一次突破之後最極端的 Swing」為結構高（低）點，較不極端的新 Swing 不會取代它。
  - 逆勢側：以「促成最近一次突破的回檔點」為受保護的價位；突破之後才出現的 Swing 不會取代它。

每個價位只會被突破一次。只使用已確認的 Swing，所以不會用到未來的資料。
"""

from collections.abc import Mapping
from dataclasses import replace
from datetime import datetime

from app.modules.smc.config import StructureConfig
from app.modules.smc.types import (
    Bar,
    BreakKind,
    Direction,
    Scope,
    StructureBreak,
    SwingKind,
    SwingPoint,
)

_NO_FLAGS: Mapping[Direction, bool] = {}
_BROKEN_SIDE = {Direction.BULLISH: SwingKind.HIGH, Direction.BEARISH: SwingKind.LOW}


def _extends(swing: SwingPoint, current: SwingPoint) -> bool:
    """新的 Swing 是否比目前的參考更極端（高點更高、低點更低）。"""
    if swing.kind is SwingKind.HIGH:
        return swing.price > current.price
    return swing.price < current.price


class StructureTracker:
    def __init__(self, scope: Scope, config: StructureConfig) -> None:
        self._scope = scope
        self._config = config
        self._trend: Direction | None = None
        self._reference: dict[SwingKind, SwingPoint | None] = {
            SwingKind.HIGH: None,
            SwingKind.LOW: None,
        }
        self._latest: dict[SwingKind, SwingPoint | None] = {
            SwingKind.HIGH: None,
            SwingKind.LOW: None,
        }
        self._last_break_time: datetime | None = None
        self._broken_time: dict[SwingKind, datetime | None] = {
            SwingKind.HIGH: None,
            SwingKind.LOW: None,
        }

    @property
    def scope(self) -> Scope:
        return self._scope

    @property
    def trend(self) -> Direction | None:
        return self._trend

    def reference(self, kind: SwingKind) -> SwingPoint | None:
        """目前尚未被突破的參考 Swing。"""
        return self._reference[kind]

    # ---- 突破 ----
    def on_bar(
        self,
        bar: Bar,
        *,
        displaced: Mapping[Direction, bool] = _NO_FLAGS,
        swept: Mapping[Direction, bool] = _NO_FLAGS,
        atr: float | None = None,
    ) -> list[StructureBreak]:
        """以「這根 K 線之前就已確認」的參考價位檢查突破。

        `displaced[d]`：突破方向 d 是否伴隨 Displacement。
        `swept[d]`：方向 d 的突破之前，是否已掃過反方向的流動性。
        `atr`：只含更早 K 線的 ATR，用來檢查最小突破距離。
        """
        breaks: list[StructureBreak] = []
        for direction in self._check_order(bar):
            level = self._reference[_BROKEN_SIDE[direction]]
            if level is None or not self._is_broken(bar, level, direction, atr):
                continue
            if self._config.require_displacement and not displaced.get(direction, False):
                continue  # 條件還沒成立：價位保留，之後的 K 線仍可完成突破
            breaks.extend(self._register(bar, level, direction, displaced, swept))
        return breaks

    @staticmethod
    def _check_order(bar: Bar) -> tuple[Direction, Direction]:
        """同一根 K 線兩側都被突破時（只會發生在影線模式），最後採用收盤方向的那一側。"""
        if bar.close >= bar.open:
            return Direction.BEARISH, Direction.BULLISH
        return Direction.BULLISH, Direction.BEARISH

    def _is_broken(
        self, bar: Bar, level: SwingPoint, direction: Direction, atr: float | None
    ) -> bool:
        config = self._config
        use_close = config.break_confirmation == "close"
        if direction is Direction.BULLISH:
            distance = (bar.close if use_close else bar.high) - level.price
        else:
            distance = level.price - (bar.close if use_close else bar.low)
        if distance <= 0:
            return False
        if config.min_break_atr > 0 and (atr is None or distance < config.min_break_atr * atr):
            return False
        return distance >= level.price * config.min_break_pct / 100

    def _register(
        self,
        bar: Bar,
        level: SwingPoint,
        direction: Direction,
        displaced: Mapping[Direction, bool],
        swept: Mapping[Direction, bool],
    ) -> list[StructureBreak]:
        trend_before = self._trend
        is_counter_trend = trend_before is direction.opposite
        event = StructureBreak(
            kind=BreakKind.CHOCH if is_counter_trend else BreakKind.BOS,
            scope=self._scope,
            direction=direction,
            level=level.price,
            level_time=level.time,
            time=bar.open_time,
            confirmed_at=bar.close_time,
            trend_before=trend_before,
            with_displacement=displaced.get(direction, False),
            after_sweep=swept.get(direction, False),
        )
        events = [event]
        if is_counter_trend and self._qualifies_as_mss(event):
            events.append(replace(event, kind=BreakKind.MSS))

        broken_side = _BROKEN_SIDE[direction]
        self._trend = direction
        self._last_break_time = bar.open_time
        self._reference[broken_side] = None
        self._broken_time[broken_side] = level.time
        if self._config.choch_reference == "protected":
            protected_side = _BROKEN_SIDE[direction.opposite]
            self._reference[protected_side] = self._unbroken_latest(protected_side)
        return events

    def _unbroken_latest(self, side: SwingKind) -> SwingPoint | None:
        """最近一個已確認、而且還沒被突破過的 Swing；每個價位只能被突破一次。"""
        latest = self._latest[side]
        broken_time = self._broken_time[side]
        if latest is None or (broken_time is not None and latest.time <= broken_time):
            return None
        return latest

    def _qualifies_as_mss(self, event: StructureBreak) -> bool:
        if self._scope.value != self._config.mss_scope or not event.with_displacement:
            return False
        return event.after_sweep or not self._config.mss_requires_sweep

    # ---- 參考價位 ----
    def on_swing(self, swing: SwingPoint) -> None:
        """納入一個剛確認的 Swing，更新參考價位。"""
        side = swing.kind
        self._latest[side] = swing
        current = self._reference[side]
        if self._config.choch_reference == "last_swing" or self._trend is None or current is None:
            self._reference[side] = swing
            return

        if side is _BROKEN_SIDE[self._trend]:
            # 順勢側：只有更極端的 Swing 才成為新的結構高（低）點
            if _extends(swing, current):
                self._reference[side] = swing
            return

        # 逆勢側：只接受「發生在最近一次突破之前（含突破當根）」、比目前參考更晚的回檔點。
        # 這種 Swing 是突破之後才被確認的回檔點；突破之後才發生的 Swing 不取代受保護的價位。
        formed_before_break = (
            self._last_break_time is not None and swing.time <= self._last_break_time
        )
        if formed_before_break and swing.time > current.time:
            self._reference[side] = swing
