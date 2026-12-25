"""多時間框架：依收盤時間合併，小週期永遠看不到尚未收盤的大週期 K 線。"""

from dataclasses import replace

import pytest

from app.core.timeframes import Timeframe
from app.modules.smc.config import SmcConfig, SwingConfig
from app.modules.smc.multi_timeframe import MultiTimeframeEngine, merge_bars
from app.modules.smc.types import Bar, EventType
from tests.fixtures.bars import make_bar, random_walk_bars

pytestmark = [pytest.mark.unit, pytest.mark.leakage]

M15, H1 = Timeframe.M15, Timeframe.H1


def flat(index: int, timeframe: Timeframe) -> Bar:
    return make_bar(index, 100.0, 101.0, 99.0, 100.0, timeframe=timeframe)


class TestMergeBars:
    def test_bars_are_ordered_by_close_time(self) -> None:
        series = {M15: [flat(i, M15) for i in range(8)], H1: [flat(i, H1) for i in range(2)]}

        merged = [(timeframe, bar.close_time) for timeframe, bar in merge_bars(series)]

        assert [moment for _, moment in merged] == sorted(moment for _, moment in merged)
        assert len(merged) == 10

    def test_larger_timeframe_comes_first_when_bars_close_together(self) -> None:
        # 01:00 同時有 15m 與 1H 收盤：先處理 1H，15m 在那一刻才看得到剛收盤的 1H
        series = {M15: [flat(i, M15) for i in range(4)], H1: [flat(0, H1)]}

        order = [timeframe for timeframe, _ in merge_bars(series)]

        assert order == [M15, M15, M15, H1, M15]

    def test_order_does_not_depend_on_how_the_series_are_listed(self) -> None:
        m15, h1 = [flat(i, M15) for i in range(8)], [flat(i, H1) for i in range(2)]

        assert list(merge_bars({M15: m15, H1: h1})) == list(merge_bars({H1: h1, M15: m15}))

    def test_empty_series_are_allowed(self) -> None:
        assert list(merge_bars({M15: [], H1: []})) == []


class TestMultiTimeframeEngine:
    def test_each_timeframe_has_its_own_engine_and_config(self) -> None:
        tight = SmcConfig(swing=SwingConfig(internal_left=1, internal_right=1))
        engines = MultiTimeframeEngine({M15: tight, H1: SmcConfig()})

        assert engines.timeframes == (M15, H1)
        assert engines.engine(M15).config is tight
        assert engines.engine(H1).config.swing.internal_left == 2

    def test_unknown_timeframe_is_rejected(self) -> None:
        engines = MultiTimeframeEngine({M15: SmcConfig()})

        with pytest.raises(ValueError, match="時間框架"):
            engines.on_bar(H1, flat(0, H1))

    def test_bar_closing_before_the_current_time_is_rejected(self) -> None:
        engines = MultiTimeframeEngine({M15: SmcConfig(), H1: SmcConfig()})
        engines.on_bar(H1, flat(0, H1))  # 01:00 收盤

        with pytest.raises(ValueError, match="收盤時間"):
            engines.on_bar(M15, flat(2, M15))  # 00:45 收盤

    def test_bar_that_is_not_as_long_as_its_timeframe_is_rejected(self) -> None:
        # 帶著整根 1H 的開高低收、收盤時間卻標成開盤後 15 分鐘：等於提早 45 分鐘看到這根 K 線
        engines = MultiTimeframeEngine({M15: SmcConfig(), H1: SmcConfig()})
        hourly = flat(0, H1)
        mislabelled = replace(hourly, close_time=hourly.open_time + M15.delta)

        with pytest.raises(ValueError, match="長度"):
            engines.on_bar(H1, mislabelled)

    def test_higher_timeframe_state_is_never_ahead_of_the_lower_timeframe(self) -> None:
        series = {
            M15: random_walk_bars(2000, seed=3, timeframe=M15),
            H1: random_walk_bars(500, seed=4, timeframe=H1, missing_ratio=0.02),
        }
        closes = [bar.close_time for bar in series[H1]]
        engines = MultiTimeframeEngine({M15: SmcConfig(), H1: SmcConfig()})
        checked = 0

        for timeframe, bar in merge_bars(series):
            engines.on_bar(timeframe, bar)
            if timeframe is not M15:
                continue
            known = [moment for moment in closes if moment <= bar.close_time]
            higher = engines.engine(H1).last_bar
            # 大週期已處理到的最後一根，正好是「此刻已收盤」的最後一根：不超前，也不落後
            assert (higher.close_time if higher else None) == (known[-1] if known else None)
            checked += 1

        assert checked == 2000
        assert engines.clock == max(series[M15][-1].close_time, series[H1][-1].close_time)

    def test_events_match_running_each_timeframe_on_its_own(self) -> None:
        series = {
            M15: random_walk_bars(800, seed=5, timeframe=M15),
            H1: random_walk_bars(200, seed=6, timeframe=H1),
        }
        engines = MultiTimeframeEngine({M15: SmcConfig(), H1: SmcConfig()})
        alone = MultiTimeframeEngine({M15: SmcConfig()})

        together = [
            event
            for timeframe, bar in merge_bars(series)
            for event in engines.on_bar(timeframe, bar)
            if timeframe is M15
        ]
        separately = [event for bar in series[M15] for event in alone.on_bar(M15, bar)]

        assert together == separately
        assert EventType.STRUCTURE_BREAK in {event.type for event in together}
