"""Silver Bullet 模型：時間窗以紐約當地時間定義，日光節約時間由時區資料處理。"""

from datetime import UTC, datetime

import pytest

from app.core.timeframes import Timeframe
from app.core.trading import TradeDirection
from tests.fixtures.setups import (
    LONG_REVERSAL,
    WITH_SESSIONS,
    detect,
    make_definition,
    mirror,
    only,
)

pytestmark = pytest.mark.unit

MODEL = "silver_bullet"
M5 = Timeframe.M5
# 冬令時間（UTC-5）：紐約 10:00–11:00 = UTC 15:00–16:00。
# 從 14:30 起，第 7 根（FVG 的中間那根）在 15:05、第 8 根在 15:10。
WINTER_START = datetime(2026, 3, 2, 14, 30, tzinfo=UTC)
# 夏令時間（UTC-4）：紐約 10:00–11:00 = UTC 14:00–15:00
SUMMER_START = datetime(2026, 7, 6, 13, 30, tzinfo=UTC)


def detect_from(start: datetime, rows: list = LONG_REVERSAL, **changes: object) -> list:
    definition = make_definition(MODEL, timeframe="5m", **changes)
    return detect(definition, rows, config=WITH_SESSIONS, timeframe=M5, start=start)


class TestInsideTheWindow:
    def test_first_gap_formed_inside_the_window_is_a_setup(self) -> None:
        index, setup = only(detect_from(WINTER_START))

        assert index == 8
        assert setup.direction is TradeDirection.LONG
        assert setup.detected_at == datetime(2026, 3, 2, 15, 15, tzinfo=UTC)
        assert setup.evidence["window"]["name"] == "silver_bullet_am"

    def test_entry_zone_is_the_gap_and_the_stop_is_below_its_three_candles(self) -> None:
        _, setup = only(detect_from(WINTER_START))

        assert (setup.entry_low, setup.entry_high) == (107.4, 108.6)
        assert setup.stop_loss == 104.0  # 第 6、7、8 根的最低價

    def test_setup_expires_when_the_window_ends(self) -> None:
        _, setup = only(detect_from(WINTER_START))

        assert setup.expires_at == datetime(2026, 3, 2, 16, 0, tzinfo=UTC)

    def test_setup_age_still_applies_when_it_is_shorter_than_the_window(self) -> None:
        _, setup = only(detect_from(WINTER_START, max_age_bars=3))

        assert setup.expires_at == datetime(2026, 3, 2, 15, 30, tzinfo=UTC)

    def test_only_the_first_gap_per_window_and_direction_by_default(self) -> None:
        setups_per_bar = detect_from(WINTER_START)

        assert setups_per_bar[9] == []  # 同一段時間窗裡的第二個多方 FVG

    def test_every_gap_in_the_window_when_first_only_is_off(self) -> None:
        setups_per_bar = detect_from(WINTER_START, params={"first_only": False})

        assert [len(setups) for setups in setups_per_bar[8:10]] == [1, 1]

    def test_bearish_gap_gives_a_short_setup(self) -> None:
        _, setup = only(detect_from(WINTER_START, mirror(LONG_REVERSAL)))

        assert setup.direction is TradeDirection.SHORT
        assert setup.stop_loss == pytest.approx(116.0)

    def test_sweep_before_the_gap_is_recorded_as_a_condition(self) -> None:
        _, setup = only(detect_from(WINTER_START, optional=["after_sweep"]))

        assert setup.optional_met == ("after_sweep",)


class TestOutsideTheWindow:
    def test_gap_formed_before_the_window_is_ignored(self) -> None:
        an_hour_earlier = datetime(2026, 3, 2, 13, 30, tzinfo=UTC)

        assert all(setups == [] for setups in detect_from(an_hour_earlier))

    def test_displacement_candle_must_be_inside_the_window_too(self) -> None:
        # 第 7 根在 14:55（時間窗之前），第 8 根在 15:00
        start = datetime(2026, 3, 2, 14, 20, tzinfo=UTC)
        setups_per_bar = detect_from(start, params={"first_only": False})

        assert setups_per_bar[8] == []
        assert len(setups_per_bar[9]) == 1  # 下一個 FVG 的三根都在時間窗內

    def test_gap_confirmed_as_the_window_closes_leaves_no_time_to_enter(self) -> None:
        # 第 8 根在 15:55 開盤、16:00 收盤：確認的同時時間窗就結束了
        start = datetime(2026, 3, 2, 15, 15, tzinfo=UTC)

        assert detect_from(start)[8] == []


class TestDaylightSaving:
    def test_window_follows_new_york_local_time_in_summer(self) -> None:
        index, setup = only(detect_from(SUMMER_START))

        assert index == 8
        assert setup.expires_at == datetime(2026, 7, 6, 15, 0, tzinfo=UTC)

    def test_same_utc_time_in_winter_is_outside_the_window(self) -> None:
        winter_same_utc = datetime(2026, 3, 2, 13, 30, tzinfo=UTC)

        assert all(setups == [] for setups in detect_from(winter_same_utc))


class TestParameters:
    def test_windows_can_be_limited(self) -> None:
        only_pm = {"windows": ["silver_bullet_pm"]}

        assert all(setups == [] for setups in detect_from(WINTER_START, params=only_pm))

    def test_at_least_one_window_is_required(self) -> None:
        with pytest.raises(ValueError, match="windows"):
            make_definition(MODEL, params={"windows": []})
