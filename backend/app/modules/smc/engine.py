"""SMC / ICT 規則引擎主體：把各個偵測器串起來，逐根處理已收盤的 K 線。

每送入一根 K 線，依固定順序處理：

1. 讀取 ATR 與平均成交量（只含更早的 K 線）。
2. Displacement。
3. 剛結束的日 / 週 / 月與交易時段 → 登記成流動性價位；固定時刻的開盤價。
4. 流動性被取走（Raid / Sweep）。
5. 結構突破（BOS / CHoCH / MSS）：只用「這根之前就已確認」的 Swing。
6. 既有區域的狀態變化（回測、失效、反轉）。
7. 新的 FVG、新的 Order Block。
8. 因為這根 K 線而確認的 Swing → 更新結構參考價位、流動性價位與 Dealing Range。

**時間保證**：處理第 k 根 K 線時回報的每一個結果，確認時間都落在
「第 k-1 根收盤之後、第 k 根收盤（含）之前」。引擎在回傳前會逐一檢查，違反時直接丟出錯誤，
所以結果不可能包含未來的資料，也不會把早就該知道的事情延後回報。
"""

from collections import deque
from dataclasses import replace
from datetime import datetime

from app.modules.smc.config import SmcConfig
from app.modules.smc.displacement import detect_displacement
from app.modules.smc.fvg import find_fvg
from app.modules.smc.indicators import RollingAtr, RollingMean
from app.modules.smc.liquidity import LiquidityBook, PeriodLevels, add_range_levels
from app.modules.smc.order_blocks import find_order_block
from app.modules.smc.premium_discount import DealingRangeTracker
from app.modules.smc.sessions import OpeningPrices, SessionTracker
from app.modules.smc.structure import StructureTracker
from app.modules.smc.summary import RecentActivity, TimeframeSummary, summarize
from app.modules.smc.swings import SwingDetector
from app.modules.smc.types import (
    Bar,
    BreakKind,
    DealingRange,
    Direction,
    Displacement,
    EngineEvent,
    EventType,
    LiquidityKind,
    LiquidityLevel,
    LiquiditySide,
    OpenPrice,
    PendingSwing,
    Scope,
    SessionRange,
    StructureBreak,
    Zone,
    ZoneKind,
)
from app.modules.smc.zones import ZoneBook, ZoneRules

_SCOPES = (Scope.INTERNAL, Scope.EXTERNAL)
# 向上突破之前被取走的是下方（賣方）流動性；向下突破之前是上方（買方）流動性
_TAKEN_BEFORE = {
    Direction.BULLISH: LiquiditySide.SELL_SIDE,
    Direction.BEARISH: LiquiditySide.BUY_SIDE,
}


def _is_contiguous(first: Bar, middle: Bar, last: Bar) -> bool:
    """三根 K 線之間沒有缺漏。"""
    return first.close_time == middle.open_time and middle.close_time == last.open_time


class LookAheadError(RuntimeError):
    """引擎回報了確認時間不在這根 K 線範圍內的結果（不應該發生）。"""


def _zone_rules(config: SmcConfig) -> dict[ZoneKind, ZoneRules]:
    fvg, order_block = config.fvg, config.order_block
    inverse = ZoneKind.INVERSE_FVG if fvg.track_inverse else None
    breaker = ZoneKind.BREAKER if order_block.track_breaker else None
    return {
        ZoneKind.FVG: ZoneRules(fvg.mitigation, fvg.invalidation, inverse, fvg.max_age_bars),
        ZoneKind.INVERSE_FVG: ZoneRules(
            fvg.mitigation, fvg.invalidation, max_age_bars=fvg.max_age_bars
        ),
        ZoneKind.ORDER_BLOCK: ZoneRules(
            "touch", order_block.invalidation, breaker, order_block.max_age_bars
        ),
        ZoneKind.BREAKER: ZoneRules(
            "touch", order_block.invalidation, max_age_bars=order_block.max_age_bars
        ),
    }


class SmcEngine:
    def __init__(self, config: SmcConfig | None = None) -> None:
        self._config = config or SmcConfig()
        swing = self._config.swing
        self._swings = {
            Scope.INTERNAL: SwingDetector(
                swing.internal_left, swing.internal_right, Scope.INTERNAL
            ),
            Scope.EXTERNAL: SwingDetector(
                swing.external_left, swing.external_right, Scope.EXTERNAL
            ),
        }
        self._structures = {
            scope: StructureTracker(scope, self._config.structure) for scope in _SCOPES
        }
        self._atr = RollingAtr(self._config.displacement.atr_period)
        self._average_volume = RollingMean(self._config.displacement.volume_period)
        self._average_body = RollingMean(self._config.displacement.momentum_period)
        self._zones = ZoneBook(_zone_rules(self._config))
        self._liquidity = LiquidityBook(self._config.liquidity)
        self._periods = PeriodLevels(self._config.liquidity)
        self._sessions = SessionTracker(self._config.session)
        self._opens = OpeningPrices(self._config.session)
        self._dealing_range = DealingRangeTracker(self._config.premium_discount)

        history_size = self._config.history_size
        self._history: deque[Bar] = deque(maxlen=history_size)
        self._displacements: deque[tuple[Direction, datetime]] = deque(maxlen=history_size)
        self._fvg_times: deque[tuple[Direction, datetime]] = deque(maxlen=history_size)
        self._bars_processed = 0
        # 最近一次出現時是第幾根 K 線
        self._last_displacement: dict[Direction, int] = {}
        self._last_raid: dict[LiquiditySide, int] = {}
        self._order_block_keys: set[tuple[Direction, datetime]] = set()
        # 目前這一串連續同方向 K 線的方向與根數
        self._run: tuple[Direction | None, int] = (None, 0)
        # 等下一根 K 線收盤、確認是否留下 FVG 的 Displacement（`require_fvg`）
        self._awaiting_fvg: Displacement | None = None
        self._activity = RecentActivity()

    # ---- 目前的狀態 ----
    @property
    def config(self) -> SmcConfig:
        return self._config

    @property
    def bars_processed(self) -> int:
        return self._bars_processed

    @property
    def last_bar(self) -> Bar | None:
        return self._history[-1] if self._history else None

    @property
    def dealing_range(self) -> DealingRange | None:
        return self._dealing_range.current

    @property
    def atr(self) -> float | None:
        """到最後一根已處理的 K 線為止（含）的 ATR；資料還不夠時為 None。"""
        return self._atr.value

    def recent_bars(self, count: int) -> list[Bar]:
        """最近 `count` 根已處理的 K 線（由舊到新）；最多回溯到 `history_size`。"""
        if count < 1:
            raise ValueError("count 必須 >= 1")
        history = self._history
        return [history[index] for index in range(max(len(history) - count, 0), len(history))]

    def trend(self, scope: Scope) -> Direction | None:
        """這一層結構目前的趨勢方向；還沒有任何突破時為 None。"""
        return self._structures[scope].trend

    def zones(self) -> list[Zone]:
        return self._zones.zones()

    def zone(self, zone_id: int) -> Zone:
        """以 id 取得價格區域目前的狀態。"""
        return self._zones.get(zone_id)

    def open_zones(self) -> list[Zone]:
        return self._zones.open_zones()

    def liquidity_levels(self) -> list[LiquidityLevel]:
        return self._liquidity.levels()

    def intact_liquidity(self) -> list[LiquidityLevel]:
        return self._liquidity.intact_levels()

    def nearest_liquidity(self, side: LiquiditySide) -> LiquidityLevel | None:
        """這一側離現價最近、尚未被取走的流動性價位；沒有則為 None。"""
        return self._liquidity.nearest_intact(side)

    def session_category(self, name: str) -> str:
        """時段的類別：session、killzone 或 macro。"""
        return self._sessions.category(name)

    def active_sessions(self, moment: datetime) -> tuple[str, ...]:
        return self._sessions.active(moment)

    def summary(self, lookback: int = 20) -> TimeframeSummary:
        """到最後一根已處理的 K 線為止的狀態摘要；`lookback` 根之內發生的事才算「最近」。"""
        last_bar = self.last_bar
        return summarize(
            activity=self._activity,
            bars_processed=self._bars_processed,
            lookback=lookback,
            last_bar=last_bar,
            bias=self.trend(Scope.EXTERNAL),
            internal_trend=self.trend(Scope.INTERNAL),
            dealing_range=self.dealing_range,
            zone_by_id=self._zones.get,
            range_config=self._config.premium_discount,
            active_sessions=self._sessions.active(last_bar.close_time) if last_bar else (),
        )

    def open_prices(self) -> dict[str, OpenPrice]:
        """目前有效的開盤價（Midnight Open、Daily Open……）。

        只包含「到最後一根 K 線為止仍是最近一次」的；已經過期的不列入
        （見 `OpeningPrices.current`）。
        """
        last_bar = self.last_bar
        return self._opens.current(last_bar.open_time) if last_bar else {}

    def pending_swings(self, scope: Scope) -> list[PendingSwing]:
        """尚未確認的 Swing 候選。只供顯示；不屬於分析結果，不可用於特徵或交易決策。"""
        return self._swings[scope].pending()

    # ---- 逐根處理 ----
    def on_bar(self, bar: Bar) -> list[EngineEvent]:
        """送入一根已收盤的 K 線，回傳因為它而確認的所有結果（依處理順序）。"""
        previous = self.last_bar
        self._check_order(bar, previous)
        atr = self._atr.value
        index = self._bars_processed

        events = self._detect_displacement(bar, previous, atr, index)
        events += self._close_windows(bar)
        events += self._take_liquidity(bar, index)
        breaks = self._check_structure(bar, atr, index)
        events += [
            EngineEvent(EventType.STRUCTURE_BREAK, item.confirmed_at, item) for item in breaks
        ]
        events += self._confirm_sweeps(breaks, bar)
        events += self._zones.update(bar)
        self._history.append(bar)
        events += self._create_fvg(atr)
        events += self._create_order_blocks(breaks)
        events += self._confirm_swings(bar, atr)

        self._atr.push(bar)
        self._average_volume.push(bar.volume)
        self._average_body.push(bar.body)
        self._bars_processed += 1
        self._check_as_of(events, bar, previous)
        self._activity.observe(index, events)
        return events

    @staticmethod
    def _check_order(bar: Bar, previous: Bar | None) -> None:
        if bar.close_time <= bar.open_time:
            raise ValueError("K 線的收盤時間必須晚於開盤時間")
        if previous is not None and bar.open_time < previous.close_time:
            raise ValueError(
                f"K 線必須依時間順序送入且不可重疊：{bar.open_time.isoformat()} "
                f"早於前一根的收盤時間 {previous.close_time.isoformat()}"
            )

    @staticmethod
    def _check_as_of(events: list[EngineEvent], bar: Bar, previous: Bar | None) -> None:
        for event in events:
            is_future = event.confirmed_at > bar.close_time
            is_stale = previous is not None and event.confirmed_at <= previous.close_time
            if is_future or is_stale:
                raise LookAheadError(
                    f"{event.type.value} 的確認時間 {event.confirmed_at.isoformat()} "
                    f"不在 K 線 {bar.open_time.isoformat()} 的範圍內"
                )

    def _detect_displacement(
        self, bar: Bar, previous: Bar | None, atr: float | None, index: int
    ) -> list[EngineEvent]:
        config = self._config.displacement
        events = self._confirm_awaiting_fvg(bar, atr, index) if config.require_fvg else []
        found = detect_displacement(
            bar,
            atr,
            self._average_volume.value,
            config,
            consecutive=self._extend_run(bar, previous),
            average_body=self._average_body.value,
        )
        if found is None:
            return events
        if config.require_fvg:
            self._awaiting_fvg = found  # 下一根收盤才知道有沒有留下 FVG
            return events
        return [*events, self._register_displacement(found, index)]

    def _extend_run(self, bar: Bar, previous: Bar | None) -> int:
        """到這根為止連續幾根同方向的 K 線。十字線或中間有缺漏的 K 線會中斷連續。"""
        direction: Direction | None = None
        if bar.is_bullish:
            direction = Direction.BULLISH
        elif bar.is_bearish:
            direction = Direction.BEARISH
        has_gap = previous is not None and bar.open_time != previous.close_time
        run_direction, run_length = self._run
        if direction is None:
            length = 0
        elif direction is run_direction and not has_gap:
            length = run_length + 1
        else:
            length = 1
        self._run = (direction, length)
        return length

    def _confirm_awaiting_fvg(self, bar: Bar, atr: float | None, index: int) -> list[EngineEvent]:
        """前一根的 Displacement 候選：這根收盤後，確認它有沒有留下同方向的 FVG。"""
        candidate, self._awaiting_fvg = self._awaiting_fvg, None
        if candidate is None or len(self._history) < 2:
            return []
        first, middle = self._history[-2], self._history[-1]
        if middle.open_time != candidate.time or not _is_contiguous(first, middle, bar):
            return []
        gap = find_fvg(first, middle, bar, atr, self._config.fvg)
        if gap is None or gap[0] is not candidate.direction:
            return []
        confirmed = replace(candidate, confirmed_at=bar.close_time)
        return [self._register_displacement(confirmed, index - 1)]

    def _register_displacement(self, found: Displacement, bar_index: int) -> EngineEvent:
        self._displacements.append((found.direction, found.time))
        self._last_displacement[found.direction] = bar_index
        return EngineEvent(EventType.DISPLACEMENT, found.confirmed_at, found)

    def _close_windows(self, bar: Bar) -> list[EngineEvent]:
        """剛結束的日 / 週 / 月與交易時段，以及固定時刻的開盤價。

        必須在檢查流動性之前，這根 K 線才取得到剛登記的價位。
        """
        events = self._periods.update(bar, self._liquidity)
        for session in self._sessions.update(bar):
            events.append(EngineEvent(EventType.SESSION_CLOSED, session.confirmed_at, session))
            events.extend(self._session_levels(session))
        for opened in self._opens.update(bar):
            events.append(EngineEvent(EventType.OPEN_PRICE, opened.confirmed_at, opened))
        range_event = self._dealing_range.on_bar(bar)
        if range_event is not None:
            events.append(range_event)
        return events

    def _session_levels(self, session: SessionRange) -> list[EngineEvent]:
        # Kill Zone 與 Macro 只是時間窗；只有一般交易時段的高低點會登記成流動性價位
        if not self._config.liquidity.track_sessions:
            return []
        if self._sessions.category(session.name) != "session":
            return []
        return add_range_levels(
            self._liquidity,
            LiquidityKind.SESSION,
            high=session.high,
            low=session.low,
            start=session.start,
            confirmed_at=session.confirmed_at,
            labels=(f"{session.name}_high", f"{session.name}_low"),
        )

    def _take_liquidity(self, bar: Bar, index: int) -> list[EngineEvent]:
        events = self._liquidity.update(bar)
        for side in LiquiditySide:
            if self._liquidity.last_raid_time(side) == bar.close_time:
                self._last_raid[side] = index
        return events

    def _check_structure(self, bar: Bar, atr: float | None, index: int) -> list[StructureBreak]:
        config = self._config.structure

        def is_recent(seen_at: int | None, lookback: int) -> bool:
            """這根 K 線（含）往回 `lookback` 根之內。"""
            return seen_at is not None and index - seen_at < lookback

        displaced = {
            direction: is_recent(
                self._last_displacement.get(direction), config.mss_displacement_lookback
            )
            for direction in Direction
        }
        swept = {
            direction: is_recent(
                self._last_raid.get(_TAKEN_BEFORE[direction]), config.mss_sweep_lookback
            )
            for direction in Direction
        }
        breaks: list[StructureBreak] = []
        for scope in _SCOPES:
            breaks.extend(
                self._structures[scope].on_bar(bar, displaced=displaced, swept=swept, atr=atr)
            )
        return breaks

    def _confirm_sweeps(self, breaks: list[StructureBreak], bar: Bar) -> list[EngineEvent]:
        """MSS 出現時，確認正在等它的 Sweep（`sweep_requires_mss`）。"""
        events: list[EngineEvent] = []
        for item in breaks:
            if item.kind is BreakKind.MSS:
                events.extend(self._liquidity.on_mss(item.direction, bar))
        return events

    def _create_fvg(self, atr: float | None) -> list[EngineEvent]:
        if len(self._history) < 3:
            return []
        first, middle, last = self._history[-3], self._history[-2], self._history[-1]
        if not _is_contiguous(first, middle, last):
            return []  # 中間有缺漏的 K 線：看到的「缺口」可能只是缺資料
        found = find_fvg(first, middle, last, atr, self._config.fvg)
        if found is None:
            return []
        direction, top, bottom = found
        with_displacement = (direction, middle.open_time) in self._displacements
        if self._config.fvg.require_displacement and not with_displacement:
            return []
        self._fvg_times.append((direction, middle.open_time))
        return [
            self._zones.add(
                ZoneKind.FVG,
                direction,
                top,
                bottom,
                time=middle.open_time,
                created_at=last.close_time,
                with_displacement=with_displacement,
            )
        ]

    def _create_order_blocks(self, breaks: list[StructureBreak]) -> list[EngineEvent]:
        config = self._config.order_block
        # MSS 與它的 CHoCH 是同一次突破，不重複處理
        relevant = [
            item
            for item in breaks
            if item.kind is not BreakKind.MSS and item.scope.value in config.scopes
        ]
        if not relevant:
            return []

        # 同一根 K 線被內部與外部結構同時認定時，記為外部（較大的結構）
        relevant.sort(key=lambda item: item.scope is not Scope.EXTERNAL)
        history = list(self._history)
        events: list[EngineEvent] = []
        for structure_break in relevant:
            candidate = find_order_block(
                history, structure_break, self._displacements, config, self._fvg_times
            )
            if candidate is None:
                continue
            key = (candidate.direction, candidate.bar.open_time)
            if key in self._order_block_keys:
                continue  # 同一根 K 線只登記一次（例如內部與外部結構同時突破）
            self._order_block_keys.add(key)
            events.append(
                self._zones.add(
                    ZoneKind.ORDER_BLOCK,
                    candidate.direction,
                    candidate.top,
                    candidate.bottom,
                    time=candidate.bar.open_time,
                    created_at=structure_break.confirmed_at,
                    scope=structure_break.scope,
                    break_kind=structure_break.kind,
                    with_displacement=candidate.with_displacement,
                    with_fvg=candidate.with_fvg,
                )
            )
        return events

    def _confirm_swings(self, bar: Bar, atr: float | None) -> list[EngineEvent]:
        liquidity_scopes = self._config.liquidity.swing_scopes
        events: list[EngineEvent] = []
        for scope in _SCOPES:
            for swing in self._swings[scope].update(bar):
                events.append(EngineEvent(EventType.SWING, swing.confirmed_at, swing))
                self._structures[scope].on_swing(swing)
                if scope.value in liquidity_scopes:
                    events.extend(self._liquidity.add_swing(swing, atr))
                range_event = self._dealing_range.on_swing(swing)
                if range_event is not None:
                    events.append(range_event)
        return events
