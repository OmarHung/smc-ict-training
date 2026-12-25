"""資料洩漏（look-ahead）防護：規則引擎在任何時刻只能使用當時已經知道的資料。

這裡檢查的是「不論走勢長什麼樣都必須成立」的性質，所以輸入用固定種子的隨機走勢
（含隨機缺漏 K 線的版本），另外再用示範資料集的真實 K 線跑一次。
"""

from dataclasses import fields
from datetime import datetime

import pytest

from app.core.config import REPO_ROOT
from app.core.timeframes import Timeframe
from app.modules.market_data.candle_files import read_candle_file
from app.modules.smc.config import (
    DisplacementConfig,
    FvgConfig,
    LiquidityConfig,
    OrderBlockConfig,
    SmcConfig,
    StructureConfig,
)
from app.modules.smc.engine import SmcEngine
from app.modules.smc.types import (
    Bar,
    EngineEvent,
    EventType,
    LiquidityStatus,
    ZoneStatus,
    bar_from_candle,
)
from tests.fixtures.bars import random_walk_bars

pytestmark = pytest.mark.leakage

BAR_COUNT = 3000
DEMO_DIR = REPO_ROOT / "data" / "raw" / "demo"

SERIES = [
    pytest.param(Timeframe.M5, 0.0, id="5m"),
    pytest.param(Timeframe.M15, 0.0, id="15m"),
    pytest.param(Timeframe.H1, 0.0, id="1H"),
    pytest.param(Timeframe.H4, 0.0, id="4H"),
    pytest.param(Timeframe.D1, 0.0, id="1D"),
    pytest.param(Timeframe.M15, 0.03, id="15m-missing-bars"),
    pytest.param(Timeframe.H1, 0.03, id="1H-missing-bars"),
]
# 區域有有效期：每一種狀態與結果都會出現
EXPIRING = SmcConfig(fvg=FvgConfig(max_age_bars=30), order_block=OrderBlockConfig(max_age_bars=120))
# 另一套定義：受保護的 CHoCH 參考、最小突破距離、Displacement 等 FVG 確認、
# Sweep 不接受單純影線而且要等 MSS……時間保證不應該因為換了定義就失效
ALTERNATIVE = SmcConfig(
    structure=StructureConfig(choch_reference="protected", min_break_atr=0.1),
    displacement=DisplacementConfig(require_fvg=True),
    fvg=FvgConfig(max_age_bars=30, mitigation="midpoint"),
    order_block=OrderBlockConfig(max_age_bars=120, boundary="body", require_displacement=False),
    liquidity=LiquidityConfig(
        reclaim_window=3, allow_wick_sweep=False, sweep_requires_mss=True, raid_on_touch=True
    ),
)
CONFIGS = [
    pytest.param(SmcConfig(), id="default"),
    pytest.param(EXPIRING, id="zones-expire"),
    pytest.param(ALTERNATIVE, id="alternative-definitions"),
]


def run(bars: list[Bar], config: SmcConfig | None = None) -> list[list[EngineEvent]]:
    engine = SmcEngine(config)
    return [engine.on_bar(bar) for bar in bars]


def moments_of(subject: object) -> list[datetime]:
    """結果物件裡所有的時間欄位（發生時間、建立時間、狀態變化時間……）。"""
    values = (getattr(subject, item.name) for item in fields(subject))  # type: ignore[arg-type]
    return [value for value in values if isinstance(value, datetime)]


def assert_confirmed_inside_own_bar(bars: list[Bar], per_bar: list[list[EngineEvent]]) -> None:
    for index, (bar, events) in enumerate(zip(bars, per_bar, strict=True)):
        for event in events:
            assert event.confirmed_at <= bar.close_time, f"第 {index} 根回報了未來才確認的結果"
            if index > 0:
                assert (
                    event.confirmed_at > bars[index - 1].close_time
                ), f"第 {index} 根回報了前一根收盤時就已確認的結果"


class TestConfirmationTime:
    @pytest.mark.parametrize(("timeframe", "missing_ratio"), SERIES)
    def test_every_result_is_confirmed_inside_the_bar_that_reported_it(
        self, timeframe: Timeframe, missing_ratio: float
    ) -> None:
        bars = random_walk_bars(BAR_COUNT, seed=7, timeframe=timeframe, missing_ratio=missing_ratio)

        per_bar = run(bars)

        assert_confirmed_inside_own_bar(bars, per_bar)

    @pytest.mark.parametrize(("timeframe", "missing_ratio"), SERIES)
    def test_no_result_refers_to_a_moment_after_its_confirmation(
        self, timeframe: Timeframe, missing_ratio: float
    ) -> None:
        bars = random_walk_bars(BAR_COUNT, seed=8, timeframe=timeframe, missing_ratio=missing_ratio)

        events = [event for bar_events in run(bars) for event in bar_events]

        assert events
        for event in events:
            assert all(moment <= event.confirmed_at for moment in moments_of(event.subject))

    @pytest.mark.parametrize("config", CONFIGS)
    def test_the_guarantee_holds_for_other_rule_definitions(self, config: SmcConfig) -> None:
        bars = random_walk_bars(BAR_COUNT, seed=9, missing_ratio=0.02)

        per_bar = run(bars, config)

        assert_confirmed_inside_own_bar(bars, per_bar)
        for event in (event for events in per_bar for event in events):
            assert all(moment <= event.confirmed_at for moment in moments_of(event.subject))

    def test_the_random_series_exercises_every_kind_of_result(self) -> None:
        # 上面的性質只有在每一種結果、每一種狀態都真的出現過時才有意義
        bars = random_walk_bars(BAR_COUNT, seed=7, timeframe=Timeframe.M15)
        engine = SmcEngine(EXPIRING)

        seen = {event.type for bar in bars for event in engine.on_bar(bar)}

        assert seen == set(EventType)
        assert {zone.status for zone in engine.zones()} == set(ZoneStatus)
        assert {level.status for level in engine.liquidity_levels()} == set(LiquidityStatus)

    def test_the_alternative_definitions_still_produce_sweeps_and_shifts(self) -> None:
        bars = random_walk_bars(BAR_COUNT, seed=9, missing_ratio=0.02)

        seen = {event.type for events in run(bars, ALTERNATIVE) for event in events}

        assert {
            EventType.DISPLACEMENT,
            EventType.STRUCTURE_BREAK,
            EventType.LIQUIDITY_SWEEP,
            EventType.ZONE_EXPIRED,
        } <= seen


class TestFutureDataCannotChangeThePast:
    @pytest.mark.parametrize("cut", [300, 1500, 2700])
    def test_changing_later_bars_leaves_earlier_results_untouched(self, cut: int) -> None:
        original = random_walk_bars(BAR_COUNT, seed=11)
        other_future = random_walk_bars(BAR_COUNT, seed=12)
        changed = original[:cut] + other_future[cut:]

        from_original, from_changed = run(original), run(changed)

        assert from_original[:cut] == from_changed[:cut]
        assert from_original[cut:] != from_changed[cut:]  # 未來確實不同，測試才有意義

    @pytest.mark.parametrize("cut", [300, 1500, 2700])
    def test_running_only_the_past_gives_the_same_results_and_state(self, cut: int) -> None:
        bars = random_walk_bars(BAR_COUNT, seed=11)
        full_engine, prefix_engine = SmcEngine(), SmcEngine()

        full = [full_engine.on_bar(bar) for bar in bars]
        prefix = [prefix_engine.on_bar(bar) for bar in bars[:cut]]

        assert prefix == full[:cut]
        moment = bars[cut - 1].close_time
        assert [(zone.id, zone.status) for zone in prefix_engine.zones()] == [
            (zone.id, zone.status_at(moment))
            for zone in full_engine.zones()
            if zone.status_at(moment) is not None
        ]

    def test_same_input_always_gives_the_same_results(self) -> None:
        bars = random_walk_bars(BAR_COUNT, seed=13, missing_ratio=0.02)

        assert run(bars) == run(bars)


class TestStateCanBeRebuiltAsOfAnyMoment:
    """最終結果裡的生命週期時間，必須足以還原任何一個過去時刻的狀態。"""

    @pytest.mark.parametrize("config", CONFIGS)
    def test_zone_and_liquidity_status_as_of_each_checkpoint(self, config: SmcConfig) -> None:
        bars = random_walk_bars(BAR_COUNT, seed=21, missing_ratio=0.01)
        engine = SmcEngine(config)
        live_zones: dict[datetime, list[tuple[int, ZoneStatus]]] = {}
        live_levels: dict[datetime, list[tuple[int, LiquidityStatus]]] = {}

        for index, bar in enumerate(bars):
            engine.on_bar(bar)
            if index % 97 == 0:
                live_zones[bar.close_time] = [(zone.id, zone.status) for zone in engine.zones()]
                live_levels[bar.close_time] = [
                    (level.id, level.status) for level in engine.liquidity_levels()
                ]

        final_zones, final_levels = engine.zones(), engine.liquidity_levels()
        assert final_zones and final_levels
        for moment, expected in live_zones.items():
            rebuilt = [(zone.id, zone.status_at(moment)) for zone in final_zones]
            assert [item for item in rebuilt if item[1] is not None] == expected
        for moment, expected_levels in live_levels.items():
            rebuilt_levels = [(level.id, level.status_at(moment)) for level in final_levels]
            assert [item for item in rebuilt_levels if item[1] is not None] == expected_levels


class TestRealMarketData:
    """示範資料集（OKX 的真實 K 線）：同樣的時間保證在真實行情上也成立。"""

    @pytest.mark.parametrize(
        ("file_name", "timeframe"),
        [
            ("okx_BTC-USDT-SWAP_15m_2026-09-01_2026-12-01.parquet", Timeframe.M15),
            ("okx_BTC-USDT-SWAP_1H_2026-01-01_2026-12-01.parquet", Timeframe.H1),
            ("okx_BTC-USDT-SWAP_4H_2024-01-01_2026-12-01.parquet", Timeframe.H4),
            ("okx_BTC-USDT-SWAP_1D_2024-01-01_2026-12-01.parquet", Timeframe.D1),
        ],
    )
    def test_engine_runs_on_real_candles_without_look_ahead(
        self, file_name: str, timeframe: Timeframe
    ) -> None:
        parsed = read_candle_file(DEMO_DIR / file_name)
        assert parsed.row_errors == ()
        bars = [bar_from_candle(candle, timeframe) for candle in parsed.candles]
        engine = SmcEngine()

        per_bar = [engine.on_bar(bar) for bar in bars]

        assert engine.bars_processed == parsed.total_rows
        assert_confirmed_inside_own_bar(bars, per_bar)
        seen = {event.type for events in per_bar for event in events}
        assert {
            EventType.SWING,
            EventType.STRUCTURE_BREAK,
            EventType.ZONE_CREATED,
            EventType.LIQUIDITY_CREATED,
            EventType.LIQUIDITY_RAID,
            EventType.DEALING_RANGE,
        } <= seen
