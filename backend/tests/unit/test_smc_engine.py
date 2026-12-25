"""規則引擎主體：各個偵測器串在一起之後，逐根 K 線回報的結果。"""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from app.core.timeframes import Timeframe
from app.modules.smc.config import (
    DisplacementConfig,
    LiquidityConfig,
    PremiumDiscountConfig,
    SessionConfig,
    SmcConfig,
    StructureConfig,
    SwingConfig,
)
from app.modules.smc.engine import SmcEngine
from app.modules.smc.types import (
    Bar,
    BreakKind,
    Direction,
    EngineEvent,
    EventType,
    LiquidityKind,
    LiquiditySide,
    LiquidityStatus,
    Scope,
    SwingKind,
    ZoneKind,
    ZoneStatus,
)
from tests.fixtures.bars import bar_time, close_time, hlc_bars, make_bar, ohlc_bars

pytestmark = pytest.mark.unit

# 只看內部結構（1/1）的小型設定：外部 Swing 需要 50 根，這些測試裡不會出現
SMALL = SmcConfig(
    swing=SwingConfig(internal_left=1, internal_right=1, external_left=50, external_right=50),
    displacement=DisplacementConfig(atr_period=3),
    liquidity=LiquidityConfig(
        swing_scopes=("internal",),
        track_previous_day=False,
        track_previous_week=False,
        track_previous_month=False,
        track_sessions=False,
    ),
    session=SessionConfig(sessions=(), opens=()),
)

# (open, high, low, close)
SCENARIO = [
    (100.0, 101.0, 99.0, 100.5),
    (100.5, 102.0, 100.0, 101.5),
    (101.5, 103.0, 101.0, 102.5),  # 2：Swing High 103
    (102.5, 102.8, 100.5, 101.0),  # 3：Swing Low 100.5，之後成為多方 Order Block
    (101.0, 106.0, 100.8, 105.5),  # 4：Displacement，收盤突破 103 → BOS
    (105.5, 108.0, 105.0, 107.5),  # 5：第 3 根高點 102.8 < 第 5 根低點 105 → 多方 FVG
    (107.5, 108.5, 104.0, 104.5),  # 6：回到 FVG 內；Swing High 108.5
    (104.5, 105.0, 102.0, 102.5),  # 7：回到 Order Block；收盤跌破 FVG 下緣
    (102.5, 103.0, 96.0, 96.5),  # 8：空方 Displacement，收盤跌破 100.5 → CHoCH + MSS
]


def feed(engine: SmcEngine, bars: list[Bar]) -> list[list[EngineEvent]]:
    return [engine.on_bar(bar) for bar in bars]


def types_of(events: list[EngineEvent]) -> list[EventType]:
    return [event.type for event in events]


def of_type(events: list[EngineEvent], event_type: EventType) -> list[EngineEvent]:
    return [event for event in events if event.type is event_type]


def break_kinds(events: list[EngineEvent]) -> list[BreakKind]:
    return [event.subject.kind for event in of_type(events, EventType.STRUCTURE_BREAK)]


def created_zone_kinds(events: list[EngineEvent]) -> list[ZoneKind]:
    return [event.subject.kind for event in of_type(events, EventType.ZONE_CREATED)]


class TestScenario:
    """一段手算過的走勢：每一根 K 線收盤時，引擎應該回報什麼。"""

    @pytest.fixture
    def per_bar(self) -> list[list[EngineEvent]]:
        return feed(SmcEngine(SMALL), ohlc_bars(SCENARIO))

    def test_event_types_reported_for_each_bar(self, per_bar: list[list[EngineEvent]]) -> None:
        assert [types_of(events) for events in per_bar] == [
            [],
            [],
            [],
            [EventType.SWING, EventType.LIQUIDITY_CREATED],
            [
                EventType.DISPLACEMENT,
                EventType.LIQUIDITY_RAID,
                EventType.STRUCTURE_BREAK,
                EventType.ZONE_CREATED,
                EventType.SWING,
                EventType.LIQUIDITY_CREATED,
            ],
            [EventType.ZONE_CREATED],
            [EventType.ZONE_MITIGATED],
            [
                EventType.ZONE_MITIGATED,
                EventType.ZONE_INVALIDATED,
                EventType.ZONE_CREATED,
                EventType.SWING,
                EventType.LIQUIDITY_CREATED,
            ],
            [
                EventType.DISPLACEMENT,
                EventType.LIQUIDITY_RAID,
                EventType.STRUCTURE_BREAK,
                EventType.STRUCTURE_BREAK,
                EventType.ZONE_INVALIDATED,
                EventType.ZONE_MITIGATED,
                EventType.ZONE_CREATED,
                EventType.ZONE_CREATED,
                EventType.ZONE_CREATED,
            ],
        ]

    def test_every_event_is_confirmed_at_the_close_of_its_bar(
        self, per_bar: list[list[EngineEvent]]
    ) -> None:
        for index, events in enumerate(per_bar):
            assert {event.confirmed_at for event in events} <= {close_time(index)}

    def test_swing_is_reported_one_bar_after_it_formed(
        self, per_bar: list[list[EngineEvent]]
    ) -> None:
        swing = per_bar[3][0].subject

        assert (swing.kind, swing.scope, swing.price) == (SwingKind.HIGH, Scope.INTERNAL, 103.0)
        assert (swing.time, swing.confirmed_at) == (bar_time(2), close_time(3))

    def test_first_break_is_a_bos_with_displacement(self, per_bar: list[list[EngineEvent]]) -> None:
        (event,) = of_type(per_bar[4], EventType.STRUCTURE_BREAK)
        structure_break = event.subject

        assert (structure_break.kind, structure_break.direction) == (
            BreakKind.BOS,
            Direction.BULLISH,
        )
        assert (structure_break.level, structure_break.level_time) == (103.0, bar_time(2))
        assert structure_break.trend_before is None
        assert structure_break.with_displacement is True
        assert structure_break.after_sweep is False

    def test_order_block_is_the_last_opposite_candle_before_the_move(
        self, per_bar: list[list[EngineEvent]]
    ) -> None:
        (event,) = of_type(per_bar[4], EventType.ZONE_CREATED)
        order_block = event.subject

        assert (order_block.kind, order_block.direction) == (
            ZoneKind.ORDER_BLOCK,
            Direction.BULLISH,
        )
        assert (order_block.top, order_block.bottom) == (102.8, 100.5)
        assert (order_block.time, order_block.created_at) == (bar_time(3), close_time(4))

    def test_fvg_exists_only_after_its_third_candle_closes(
        self, per_bar: list[list[EngineEvent]]
    ) -> None:
        (event,) = per_bar[5]
        gap = event.subject

        assert (gap.kind, gap.direction) == (ZoneKind.FVG, Direction.BULLISH)
        assert (gap.top, gap.bottom) == (105.0, 102.8)
        assert (gap.time, gap.created_at) == (bar_time(4), close_time(5))

    def test_fvg_is_mitigated_then_invalidated_and_flips_to_an_inverse_fvg(
        self, per_bar: list[list[EngineEvent]]
    ) -> None:
        mitigated = per_bar[6][0].subject
        invalidated = of_type(per_bar[7], EventType.ZONE_INVALIDATED)[0].subject
        inverse = of_type(per_bar[7], EventType.ZONE_CREATED)[0].subject

        assert (mitigated.kind, mitigated.mitigated_at) == (ZoneKind.FVG, close_time(6))
        assert mitigated.fill_ratio == pytest.approx(1.0 / 2.2)
        assert (invalidated.id, invalidated.invalidated_at) == (mitigated.id, close_time(7))
        assert (inverse.kind, inverse.direction) == (ZoneKind.INVERSE_FVG, Direction.BEARISH)
        assert (inverse.top, inverse.bottom) == (105.0, 102.8)
        assert (inverse.origin_zone_id, inverse.created_at) == (mitigated.id, close_time(7))

    def test_counter_trend_break_with_displacement_is_a_choch_and_an_mss(
        self, per_bar: list[list[EngineEvent]]
    ) -> None:
        choch, mss = (event.subject for event in of_type(per_bar[8], EventType.STRUCTURE_BREAK))

        assert (choch.kind, mss.kind) == (BreakKind.CHOCH, BreakKind.MSS)
        assert (choch.direction, choch.level) == (Direction.BEARISH, 100.5)
        assert choch.trend_before is Direction.BULLISH
        assert choch.with_displacement is True
        # 買方流動性（103）在第 4 根被取走，之後才出現這次向下突破
        assert choch.after_sweep is True

    def test_zones_created_by_the_reversal_bar(self, per_bar: list[list[EngineEvent]]) -> None:
        breaker, gap, order_block = (
            event.subject for event in of_type(per_bar[8], EventType.ZONE_CREATED)
        )

        assert (breaker.kind, breaker.direction) == (ZoneKind.BREAKER, Direction.BEARISH)
        assert (breaker.top, breaker.bottom) == (102.8, 100.5)
        assert (gap.kind, gap.direction, gap.top, gap.bottom) == (
            ZoneKind.FVG,
            Direction.BEARISH,
            104.0,
            103.0,
        )
        assert (order_block.kind, order_block.direction) == (
            ZoneKind.ORDER_BLOCK,
            Direction.BEARISH,
        )
        # 走勢起點是第 6 根（最高點）；往回最後一根陽線是第 5 根
        assert (order_block.top, order_block.bottom, order_block.time) == (
            108.0,
            105.0,
            bar_time(5),
        )

    def test_liquidity_above_the_swing_high_is_raided_but_not_swept(
        self, per_bar: list[list[EngineEvent]]
    ) -> None:
        (raid,) = of_type(per_bar[4], EventType.LIQUIDITY_RAID)

        assert (raid.subject.side, raid.subject.price) == (LiquiditySide.BUY_SIDE, 103.0)
        assert raid.subject.status is LiquidityStatus.RAIDED
        assert of_type(per_bar[4], EventType.LIQUIDITY_SWEEP) == []


class TestEngineState:
    def test_state_after_the_scenario(self) -> None:
        engine = SmcEngine(SMALL)
        bars = ohlc_bars(SCENARIO)

        feed(engine, bars)

        assert engine.bars_processed == len(bars)
        assert engine.last_bar == bars[-1]
        assert engine.trend(Scope.INTERNAL) is Direction.BEARISH
        assert engine.trend(Scope.EXTERNAL) is None
        assert [(zone.kind, zone.status) for zone in engine.zones()] == [
            (ZoneKind.ORDER_BLOCK, ZoneStatus.INVALIDATED),
            (ZoneKind.FVG, ZoneStatus.INVALIDATED),
            (ZoneKind.INVERSE_FVG, ZoneStatus.MITIGATED),
            (ZoneKind.BREAKER, ZoneStatus.ACTIVE),
            (ZoneKind.FVG, ZoneStatus.ACTIVE),
            (ZoneKind.ORDER_BLOCK, ZoneStatus.ACTIVE),
        ]
        assert [zone.id for zone in engine.open_zones()] == [3, 4, 5, 6]
        assert [(level.price, level.status) for level in engine.liquidity_levels()] == [
            (103.0, LiquidityStatus.RAIDED),
            (100.5, LiquidityStatus.RAIDED),
            (108.5, LiquidityStatus.INTACT),
        ]
        assert [level.price for level in engine.intact_liquidity()] == [108.5]

    def test_new_engine_has_no_state(self) -> None:
        engine = SmcEngine()

        assert engine.bars_processed == 0
        assert engine.last_bar is None
        assert engine.dealing_range is None
        assert engine.zones() == []
        assert engine.liquidity_levels() == []

    def test_dealing_range_follows_the_confirmed_swings(self) -> None:
        config = replace(SMALL, premium_discount=PremiumDiscountConfig(scope="internal"))
        engine = SmcEngine(config)

        per_bar = feed(engine, ohlc_bars(SCENARIO))

        (first,) = of_type(per_bar[4], EventType.DEALING_RANGE)
        assert (first.subject.low, first.subject.high) == (100.5, 103.0)
        assert first.subject.direction is Direction.BEARISH  # 高點（第 2 根）在低點（第 3 根）之前
        assert first.confirmed_at == close_time(4)
        assert engine.dealing_range is not None
        assert (engine.dealing_range.low, engine.dealing_range.high) == (100.5, 108.5)
        assert engine.dealing_range.direction is Direction.BULLISH


class TestMarketStructureShift:
    def test_counter_trend_break_without_displacement_is_only_a_choch(self) -> None:
        rows = [*SCENARIO[:8], (102.5, 103.0, 99.0, 99.5)]

        per_bar = feed(SmcEngine(SMALL), ohlc_bars(rows))

        assert of_type(per_bar[8], EventType.DISPLACEMENT) == []
        assert break_kinds(per_bar[8]) == [BreakKind.CHOCH]
        # 沒有 Displacement 的突破不建立 Order Block
        assert ZoneKind.ORDER_BLOCK not in created_zone_kinds(per_bar[8])

    @pytest.mark.parametrize(
        ("lookback", "expected"),
        [(3, [BreakKind.CHOCH, BreakKind.MSS]), (2, [BreakKind.CHOCH])],
    )
    def test_displacement_shortly_before_the_break_counts(
        self, lookback: int, expected: list[BreakKind]
    ) -> None:
        # 門檻 0.85：第 6 根（實體 3、ATR 3.5）是空方 Displacement，第 8 根（實體 2.9）不是
        config = replace(
            SMALL,
            displacement=DisplacementConfig(atr_period=3, min_body_atr=0.85),
            structure=StructureConfig(mss_displacement_lookback=lookback),
        )
        rows = [*SCENARIO[:8], (102.5, 103.0, 99.4, 99.6)]

        per_bar = feed(SmcEngine(config), ohlc_bars(rows))

        assert [event.subject.time for event in of_type(per_bar[6], EventType.DISPLACEMENT)] == [
            bar_time(6)
        ]
        assert of_type(per_bar[8], EventType.DISPLACEMENT) == []
        assert break_kinds(per_bar[8]) == expected

    @pytest.mark.parametrize(
        ("sweep_lookback", "expected"),
        [(20, [BreakKind.CHOCH, BreakKind.MSS]), (2, [BreakKind.CHOCH])],
    )
    def test_mss_can_require_a_prior_liquidity_raid(
        self, sweep_lookback: int, expected: list[BreakKind]
    ) -> None:
        config = replace(
            SMALL,
            structure=StructureConfig(mss_requires_sweep=True, mss_sweep_lookback=sweep_lookback),
        )

        per_bar = feed(SmcEngine(config), ohlc_bars(SCENARIO))

        assert break_kinds(per_bar[8]) == expected


class TestConfirmationOptions:
    """突破與 Displacement 的額外確認條件，接上引擎自己算出來的 ATR、連續根數與平均實體。"""

    def displacement_times(self, per_bar: list[list[EngineEvent]]) -> list[object]:
        return [
            event.subject.time
            for events in per_bar
            for event in of_type(events, EventType.DISPLACEMENT)
        ]

    def test_break_must_clear_the_level_by_a_multiple_of_the_atr(self) -> None:
        # 第 4 根超過 103 共 2.5，但 1.3 × ATR(2.1) = 2.73；第 5 根超過 4.5 >= 1.3 × 3.17
        config = replace(SMALL, structure=StructureConfig(min_break_atr=1.3))

        per_bar = feed(SmcEngine(config), ohlc_bars(SCENARIO[:6]))

        assert break_kinds(per_bar[4]) == []
        (event,) = of_type(per_bar[5], EventType.STRUCTURE_BREAK)
        assert (event.subject.level, event.subject.time) == (103.0, bar_time(5))

    def test_displacement_can_require_consecutive_candles(self) -> None:
        # 第 4 根之前是陰線（連續 1 根）；第 6、7、8 根連續三根陰線
        config = replace(SMALL, displacement=DisplacementConfig(atr_period=3, min_consecutive=2))

        per_bar = feed(SmcEngine(config), ohlc_bars(SCENARIO))

        assert self.displacement_times(per_bar) == [bar_time(8)]
        assert of_type(per_bar[8], EventType.DISPLACEMENT)[0].subject.consecutive == 3

    def test_displacement_can_require_relative_momentum(self) -> None:
        # 前三根平均實體：第 4 根之前 (1 + 1 + 1.5) / 3，第 8 根之前 (2 + 3 + 2) / 3
        config = replace(
            SMALL,
            displacement=DisplacementConfig(atr_period=3, min_relative_body=3.0, momentum_period=3),
        )

        per_bar = feed(SmcEngine(config), ohlc_bars(SCENARIO))

        assert self.displacement_times(per_bar) == [bar_time(4)]  # 第 8 根只有 2.57 倍
        found = of_type(per_bar[4], EventType.DISPLACEMENT)[0].subject
        assert found.relative_body == pytest.approx(4.5 / (3.5 / 3))

    def test_displacement_waiting_for_an_fvg_is_confirmed_one_bar_later(self) -> None:
        config = replace(SMALL, displacement=DisplacementConfig(atr_period=3, require_fvg=True))
        # 第 9 根高點 102.5 沒有留下缺口（第 7 根低點 102），所以第 8 根不算 Displacement
        rows = [*SCENARIO, (96.5, 102.5, 96.2, 102.0)]

        per_bar = feed(SmcEngine(config), ohlc_bars(rows))

        assert self.displacement_times(per_bar) == [bar_time(4)]
        (event,) = of_type(per_bar[5], EventType.DISPLACEMENT)
        assert (event.subject.time, event.confirmed_at) == (bar_time(4), close_time(5))
        # 第 4 根收盤時還不知道它是不是 Displacement：突破不帶 Displacement，也不建立 Order Block
        (structure_break,) = of_type(per_bar[4], EventType.STRUCTURE_BREAK)
        assert structure_break.subject.with_displacement is False
        assert created_zone_kinds(per_bar[4]) == []
        assert break_kinds(per_bar[8]) == [BreakKind.CHOCH]

    def test_pending_swings_are_available_for_display_only(self) -> None:
        engine = SmcEngine(SMALL)

        per_bar = feed(engine, ohlc_bars(SCENARIO[:3]))

        (candidate,) = engine.pending_swings(Scope.INTERNAL)
        assert (candidate.kind, candidate.price, candidate.bars_remaining) == (
            SwingKind.HIGH,
            103.0,
            1,
        )
        assert per_bar[2] == []  # 候選不會出現在回報的結果裡


class TestSweepConfirmation:
    def test_sweep_waiting_for_an_mss_is_confirmed_by_the_engine(self) -> None:
        # 越過就算取走、但要等反方向的 MSS 才算 Sweep：103 在第 4 根被越過，第 8 根出現空方 MSS
        config = replace(
            SMALL,
            liquidity=replace(
                SMALL.liquidity, sweep_requires_reclaim=False, sweep_requires_mss=True
            ),
        )
        engine = SmcEngine(config)

        per_bar = feed(engine, ohlc_bars(SCENARIO))

        assert of_type(per_bar[4], EventType.LIQUIDITY_SWEEP) == []
        (sweep,) = of_type(per_bar[8], EventType.LIQUIDITY_SWEEP)
        assert (sweep.subject.price, sweep.subject.raided_at, sweep.subject.swept_at) == (
            103.0,
            close_time(4),
            close_time(8),
        )
        # 同一根被取走的下方流動性（100.5）要等「向上」的 MSS，這裡沒有
        assert engine.liquidity_levels()[1].status is LiquidityStatus.RAIDED

    def test_swing_liquidity_is_tracked_for_both_scopes_by_default(self) -> None:
        assert SmcConfig().liquidity.swing_scopes == ("internal", "external")


class TestZoneCreation:
    def test_fvg_needs_three_consecutive_candles(self) -> None:
        first = make_bar(0, 100.0, 101.0, 99.0, 100.0)
        second = make_bar(1, 100.0, 104.0, 100.0, 103.5)
        third = make_bar(2, 103.5, 107.0, 103.0, 106.0)

        per_bar = feed(SmcEngine(SMALL), [first, second, third])

        (event,) = of_type(per_bar[2], EventType.ZONE_CREATED)
        assert (event.subject.top, event.subject.bottom) == (103.0, 101.0)
        assert event.subject.time == bar_time(1)

    def test_fvg_is_not_created_across_a_missing_candle(self) -> None:
        first = make_bar(0, 100.0, 101.0, 99.0, 100.0)
        second = make_bar(1, 100.0, 104.0, 100.0, 103.5)
        after_gap = make_bar(3, 106.0, 108.0, 105.0, 107.0)  # 第 2 根缺漏

        per_bar = feed(SmcEngine(SMALL), [first, second, after_gap])

        assert all(of_type(events, EventType.ZONE_CREATED) == [] for events in per_bar)

    def test_same_candle_is_not_registered_as_an_order_block_twice(self) -> None:
        # 內部與外部結構用相同的 Swing 定義，會在同一根 K 線各自回報 BOS
        config = replace(
            SMALL,
            swing=SwingConfig(internal_left=1, internal_right=1, external_left=1, external_right=1),
        )

        per_bar = feed(SmcEngine(config), ohlc_bars(SCENARIO[:5]))

        breaks = of_type(per_bar[4], EventType.STRUCTURE_BREAK)
        assert [event.subject.scope for event in breaks] == [Scope.INTERNAL, Scope.EXTERNAL]
        assert created_zone_kinds(per_bar[4]) == [ZoneKind.ORDER_BLOCK]

    def test_order_blocks_only_come_from_the_configured_scopes(self) -> None:
        config = replace(SMALL, order_block=replace(SMALL.order_block, scopes=("external",)))

        per_bar = feed(SmcEngine(config), ohlc_bars(SCENARIO[:5]))

        assert break_kinds(per_bar[4]) == [BreakKind.BOS]
        assert created_zone_kinds(per_bar[4]) == []


class TestZoneContext:
    def zone_created(self, events: list[EngineEvent], kind: ZoneKind) -> object:
        (found,) = [
            event.subject
            for event in of_type(events, EventType.ZONE_CREATED)
            if event.subject.kind is kind
        ]
        return found

    def test_order_block_records_what_the_move_that_created_it_looked_like(self) -> None:
        per_bar = feed(SmcEngine(SMALL), ohlc_bars(SCENARIO))

        first = self.zone_created(per_bar[4], ZoneKind.ORDER_BLOCK)
        second = self.zone_created(per_bar[8], ZoneKind.ORDER_BLOCK)

        assert (first.scope, first.break_kind) == (Scope.INTERNAL, BreakKind.BOS)
        # 第 4 根收盤時，它留下的 FVG 還不存在（要等第 5 根收盤）
        assert (first.with_displacement, first.with_fvg) == (True, False)
        assert (second.scope, second.break_kind) == (Scope.INTERNAL, BreakKind.CHOCH)
        # 走勢（第 6 到 8 根）中，第 7 根留下了空方 FVG
        assert (second.with_displacement, second.with_fvg) == (True, True)

    def test_order_block_seen_by_both_scopes_is_recorded_as_external(self) -> None:
        config = replace(
            SMALL,
            swing=SwingConfig(internal_left=1, internal_right=1, external_left=1, external_right=1),
        )

        per_bar = feed(SmcEngine(config), ohlc_bars(SCENARIO[:5]))

        assert self.zone_created(per_bar[4], ZoneKind.ORDER_BLOCK).scope is Scope.EXTERNAL

    def test_order_block_can_require_an_fvg_in_the_move(self) -> None:
        config = replace(SMALL, order_block=replace(SMALL.order_block, require_fvg=True))

        per_bar = feed(SmcEngine(config), ohlc_bars(SCENARIO))

        assert ZoneKind.ORDER_BLOCK not in created_zone_kinds(per_bar[4])
        assert ZoneKind.ORDER_BLOCK in created_zone_kinds(per_bar[8])

    def test_fvg_records_whether_its_middle_candle_was_a_displacement(self) -> None:
        per_bar = feed(SmcEngine(SMALL), ohlc_bars(SCENARIO))

        assert self.zone_created(per_bar[5], ZoneKind.FVG).with_displacement is True
        assert self.zone_created(per_bar[8], ZoneKind.FVG).with_displacement is False

    def test_fvg_can_require_a_displacement(self) -> None:
        config = replace(SMALL, fvg=replace(SMALL.fvg, require_displacement=True))

        per_bar = feed(SmcEngine(config), ohlc_bars(SCENARIO))

        assert created_zone_kinds(per_bar[5]) == [ZoneKind.FVG]
        assert ZoneKind.FVG not in created_zone_kinds(per_bar[8])

    def test_fvg_validity_period(self) -> None:
        config = replace(SMALL, fvg=replace(SMALL.fvg, max_age_bars=1))
        engine = SmcEngine(config)

        per_bar = feed(engine, ohlc_bars(SCENARIO[:8]))

        # 第 5 根建立、第 6 根回測後到期；第 7 根收盤跌破時它已經不是有效區域，不會反轉
        assert types_of(per_bar[6]) == [EventType.ZONE_MITIGATED, EventType.ZONE_EXPIRED]
        assert ZoneKind.INVERSE_FVG not in [zone.kind for zone in engine.zones()]
        assert engine.zones()[1].status is ZoneStatus.EXPIRED


class TestSessions:
    MONDAY = datetime(2026, 3, 2, tzinfo=UTC)

    def hourly_bars(self) -> list[Bar]:
        # 每根只上移 0.1，前後 K 線互相重疊，不會形成 FVG
        rows = [(100.0 + 0.1 * i, 99.0 + 0.1 * i, 99.5 + 0.1 * i) for i in range(12)]
        return hlc_bars(rows, timeframe=Timeframe.H1, start=self.MONDAY)

    def closed_sessions(self, per_bar: list[list[EngineEvent]]) -> dict[int, list[str]]:
        return {
            index: [event.subject.name for event in of_type(events, EventType.SESSION_CLOSED)]
            for index, events in enumerate(per_bar)
            if of_type(events, EventType.SESSION_CLOSED)
        }

    def test_sessions_are_reported_when_their_last_candle_closes(self) -> None:
        # 2026-03-02 紐約是冬令時間：亞洲 01–05 UTC、倫敦 07–10 UTC、Silver Bullet 08–09 UTC
        per_bar = feed(SmcEngine(), self.hourly_bars())

        assert self.closed_sessions(per_bar) == {
            4: ["asia"],
            8: ["silver_bullet_london"],
            9: ["london", "london_killzone"],
        }
        london = of_type(per_bar[9], EventType.SESSION_CLOSED)[0].subject
        assert (london.high, london.low) == (pytest.approx(100.9), pytest.approx(99.7))
        assert london.confirmed_at == datetime(2026, 3, 2, 10, tzinfo=UTC)

    def test_session_highs_and_lows_become_liquidity_levels(self) -> None:
        engine = SmcEngine()

        per_bar = feed(engine, self.hourly_bars())

        session_levels = [
            level for level in engine.liquidity_levels() if level.kind is LiquidityKind.SESSION
        ]
        # Kill Zone 與 Macro 只是時間窗，不登記流動性價位
        assert [level.label for level in session_levels] == [
            "asia_high",
            "asia_low",
            "london_high",
            "london_low",
        ]
        asia_high = session_levels[0]
        assert asia_high.side is LiquiditySide.BUY_SIDE
        assert asia_high.price == pytest.approx(100.4)
        assert asia_high.created_at == datetime(2026, 3, 2, 5, tzinfo=UTC)
        # 下一根（05:00）高點 100.5 越過亞洲高點後收在下方 → Raid 之後 Sweep
        taken = [event for event in per_bar[5] if event.type is not EventType.OPEN_PRICE]
        assert types_of(taken) == [EventType.LIQUIDITY_RAID, EventType.LIQUIDITY_SWEEP]
        assert taken[0].subject.label == "asia_high"

    def test_session_levels_can_be_turned_off(self) -> None:
        config = SmcConfig(liquidity=LiquidityConfig(track_sessions=False))
        engine = SmcEngine(config)

        per_bar = feed(engine, self.hourly_bars())

        assert list(self.closed_sessions(per_bar)) == [4, 8, 9]
        assert engine.liquidity_levels() == []

    def test_opening_prices_are_reported_and_remembered(self) -> None:
        engine = SmcEngine()

        per_bar = feed(engine, self.hourly_bars())

        opens = {
            index: [event.subject.name for event in of_type(events, EventType.OPEN_PRICE)]
            for index, events in enumerate(per_bar)
            if of_type(events, EventType.OPEN_PRICE)
        }
        # 00:00 UTC 是 Daily Open；05:00 UTC 是紐約午夜（冬令時間）
        assert opens == {0: ["daily_open"], 5: ["midnight_open"]}
        # 第 5 根的開盤價等於第 4 根的收盤價 99.5 + 0.4
        assert engine.open_prices()["midnight_open"].price == pytest.approx(99.9)
        assert engine.open_prices()["daily_open"].time == self.MONDAY

    def test_open_prices_leave_out_an_open_that_is_no_longer_the_current_one(self) -> None:
        # 隔天 00:00 的那一根缺漏：昨天的 Daily Open 不可以當成今天的
        rows = [(100.0 + 0.1 * i, 99.0 + 0.1 * i, 99.5 + 0.1 * i) for i in range(27)]
        bars = hlc_bars(rows, timeframe=Timeframe.H1, start=self.MONDAY)
        engine = SmcEngine()

        feed(engine, bars[:24])
        same_day = engine.open_prices()
        feed(engine, bars[25:])
        next_day = engine.open_prices()

        assert same_day["daily_open"].time == self.MONDAY
        assert "daily_open" not in next_day
        # 紐約午夜（05:00 UTC）：星期一的到星期二 02:00 UTC 仍是目前這一個
        assert next_day["midnight_open"].time == self.MONDAY + timedelta(hours=5)

    def test_dealing_range_can_follow_the_previous_day(self) -> None:
        config = SmcConfig(premium_discount=PremiumDiscountConfig(source="day"))
        rows = [(100.0 + 0.1 * i, 99.0 + 0.1 * i, 99.5 + 0.1 * i) for i in range(24)]
        engine = SmcEngine(config)

        per_bar = feed(engine, hlc_bars(rows, timeframe=Timeframe.H1, start=self.MONDAY))

        (event,) = of_type(per_bar[23], EventType.DEALING_RANGE)
        assert (event.subject.low, event.subject.high) == (
            pytest.approx(99.0),
            pytest.approx(102.3),
        )
        assert event.subject.direction is Direction.BULLISH
        assert engine.dealing_range == event.subject

    def test_active_sessions_at_a_moment(self) -> None:
        engine = SmcEngine()

        assert engine.active_sessions(datetime(2026, 3, 2, 8, 30, tzinfo=UTC)) == (
            "london",
            "london_killzone",
            "silver_bullet_london",
        )
        assert engine.active_sessions(datetime(2026, 3, 2, 6, tzinfo=UTC)) == ()


class TestBarOrder:
    def test_bars_must_arrive_in_order(self) -> None:
        engine = SmcEngine(SMALL)
        engine.on_bar(make_bar(1, 100.0, 101.0, 99.0, 100.0))

        with pytest.raises(ValueError, match="順序"):
            engine.on_bar(make_bar(0, 100.0, 101.0, 99.0, 100.0))

    def test_same_bar_cannot_be_fed_twice(self) -> None:
        engine = SmcEngine(SMALL)
        bar = make_bar(0, 100.0, 101.0, 99.0, 100.0)
        engine.on_bar(bar)

        with pytest.raises(ValueError, match="順序"):
            engine.on_bar(bar)

    def test_overlapping_bars_are_rejected(self) -> None:
        engine = SmcEngine(SMALL)
        engine.on_bar(make_bar(0, 100.0, 101.0, 99.0, 100.0, timeframe=Timeframe.H1))

        with pytest.raises(ValueError, match="順序"):
            engine.on_bar(make_bar(1, 100.0, 101.0, 99.0, 100.0, timeframe=Timeframe.M15))

    def test_rejected_bar_leaves_the_engine_unchanged(self) -> None:
        engine = SmcEngine(SMALL)
        bars = ohlc_bars(SCENARIO)
        feed(engine, bars[:4])

        with pytest.raises(ValueError, match="順序"):
            engine.on_bar(bars[2])
        rest = feed(engine, bars[4:])

        assert engine.bars_processed == len(bars)
        assert break_kinds(rest[0]) == [BreakKind.BOS]
