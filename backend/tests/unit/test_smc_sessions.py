"""時間視窗、交易時段（含日光節約時間）與 Premium / Discount 的測試。"""

from datetime import UTC, datetime, time
from zoneinfo import ZoneInfo

import pytest

from app.core.timeframes import Timeframe
from app.modules.smc.config import (
    OpenDefinition,
    PremiumDiscountConfig,
    SessionConfig,
    SessionDefinition,
)
from app.modules.smc.premium_discount import (
    DealingRangeTracker,
    PriceZone,
    is_in_ote,
    ote_bounds,
    price_zone,
    range_position,
)
from app.modules.smc.sessions import OpeningPrices, SessionTracker, session_window
from app.modules.smc.types import (
    DealingRange,
    Direction,
    EventType,
    Scope,
    SwingKind,
    SwingPoint,
)
from app.modules.smc.windows import Window, WindowRange, period_window
from tests.fixtures.bars import BAR_START, bar_time, close_time, make_bar

pytestmark = pytest.mark.unit

NEW_YORK = "America/New_York"
LONDON = SessionDefinition("london", NEW_YORK, time(2, 0), time(5, 0))
ASIA = SessionDefinition("asia", NEW_YORK, time(20, 0), time(0, 0))
LATE_NIGHT = SessionDefinition("late_night", NEW_YORK, time(22, 0), time(2, 0))


def utc(*args: int) -> datetime:
    return datetime(*args, tzinfo=UTC)


class TestSessionWindow:
    def test_winter_session_uses_the_standard_time_offset(self) -> None:
        # 2026-01-15 紐約是 EST（UTC-5）：02:00–05:00 = 07:00–10:00 UTC
        window = session_window(LONDON, utc(2026, 1, 15, 8))

        assert window == Window(utc(2026, 1, 15, 7), utc(2026, 1, 15, 10))

    def test_summer_session_shifts_with_daylight_saving_time(self) -> None:
        # 2026-07-15 紐約是 EDT（UTC-4）：02:00–05:00 = 06:00–09:00 UTC
        window = session_window(LONDON, utc(2026, 7, 15, 8))

        assert window == Window(utc(2026, 7, 15, 6), utc(2026, 7, 15, 9))

    def test_same_utc_time_is_inside_in_summer_but_outside_in_winter(self) -> None:
        assert session_window(LONDON, utc(2026, 7, 15, 6, 30)) is not None
        assert session_window(LONDON, utc(2026, 1, 15, 6, 30)) is None

    def test_start_is_inclusive_and_end_is_exclusive(self) -> None:
        assert session_window(LONDON, utc(2026, 1, 15, 7)) is not None
        assert session_window(LONDON, utc(2026, 1, 15, 10)) is None

    def test_session_ending_at_midnight(self) -> None:
        # 20:00–00:00 EST = 隔天 01:00–05:00 UTC
        window = session_window(ASIA, utc(2026, 1, 16, 2))

        assert window == Window(utc(2026, 1, 16, 1), utc(2026, 1, 16, 5))

    def test_session_crossing_midnight_seen_from_after_midnight(self) -> None:
        # 紐約 01-15 01:00（= 06:00 UTC）屬於 01-14 22:00 開始的那一段
        window = session_window(LATE_NIGHT, utc(2026, 1, 15, 6))

        assert window == Window(utc(2026, 1, 15, 3), utc(2026, 1, 15, 7))

    def test_session_crossing_midnight_seen_from_before_midnight(self) -> None:
        window = session_window(LATE_NIGHT, utc(2026, 1, 15, 4))

        assert window == Window(utc(2026, 1, 15, 3), utc(2026, 1, 15, 7))

    def test_moment_between_sessions_has_no_window(self) -> None:
        assert session_window(LATE_NIGHT, utc(2026, 1, 15, 12)) is None


def hourly(index: int, high: float, low: float) -> object:
    return make_bar(index, low, high, low, high, timeframe=Timeframe.H1)


WINDOW = Window(bar_time(2, timeframe=Timeframe.H1), bar_time(5, timeframe=Timeframe.H1))


def in_window(index: int) -> Window | None:
    return WINDOW if 2 <= index < 5 else None


class TestWindowRange:
    def feed(self, rows: dict[int, tuple[float, float]]) -> dict[int, list]:
        tracker = WindowRange()
        return {
            index: tracker.update(hourly(index, high, low), in_window(index))
            for index, (high, low) in rows.items()
        }

    def test_range_is_reported_when_the_last_bar_of_the_window_closes(self) -> None:
        results = self.feed({1: (9, 8), 2: (11, 10), 3: (15, 9), 4: (12, 7), 5: (20, 1)})

        assert [index for index, found in results.items() if found] == [4]
        (completed,) = results[4]
        assert (completed.high, completed.low) == (15, 7)
        assert (completed.start, completed.end) == (WINDOW.start, WINDOW.end)
        assert completed.confirmed_at == WINDOW.end

    def test_missing_last_bar_is_reported_late_but_dated_at_the_window_end(self) -> None:
        results = self.feed({2: (11, 10), 3: (15, 9), 6: (20, 1)})

        assert [index for index, found in results.items() if found] == [6]
        (completed,) = results[6]
        assert (completed.high, completed.low) == (15, 9)
        assert completed.confirmed_at == WINDOW.end  # 不晚於觸發它的那根 K 線的開盤時間

    def test_window_not_covered_from_its_start_is_not_reported(self) -> None:
        # 資料從視窗中途才開始：算出來的高低點不是整個視窗的高低點
        results = self.feed({3: (15, 9), 4: (12, 7), 5: (20, 1)})

        assert all(found == [] for found in results.values())

    def test_range_is_reported_only_once(self) -> None:
        tracker = WindowRange()
        for index in (2, 3, 4):
            tracker.update(hourly(index, 10, 9), WINDOW)

        assert tracker.update(hourly(5, 10, 9), None) == []

    def test_bar_longer_than_the_window_is_ignored(self) -> None:
        tracker = WindowRange()
        daily = make_bar(0, 9, 10, 8, 9, timeframe=Timeframe.D1)
        one_hour = Window(BAR_START, bar_time(1, timeframe=Timeframe.H1))

        assert tracker.update(daily, one_hour) == []

    def test_bar_straddling_the_window_end_is_not_part_of_the_window(self) -> None:
        # 04:00–08:00 的 K 線跨過 06:00：它的高低點有一部分發生在視窗之外，
        # 而視窗的最後兩個小時又沒有別的資料，所以這個視窗不回報
        tracker = WindowRange()
        six_hours = Window(BAR_START, BAR_START.replace(hour=6))
        first = make_bar(0, 9, 10, 8, 9, timeframe=Timeframe.H4)
        straddling = make_bar(1, 9, 12, 7, 9, timeframe=Timeframe.H4)
        later = make_bar(2, 9, 12, 7, 9, timeframe=Timeframe.H4)

        results = [
            tracker.update(first, six_hours),
            tracker.update(straddling, six_hours),
            tracker.update(later, None),
        ]

        assert results == [[], [], []]

    def test_window_starting_between_two_bars_is_not_reported(self) -> None:
        # 視窗從 02:30 開始，但 1H K 線只在整點開盤：02:30–03:00 沒有可用的資料
        tracker = WindowRange()
        from_half_past = Window(WINDOW.start.replace(minute=30), WINDOW.end)

        results = [tracker.update(hourly(index, 10, 9), from_half_past) for index in (3, 4)]
        results.append(tracker.update(hourly(5, 10, 9), None))

        assert results == [[], [], []]

    def test_range_records_its_open_close_and_when_the_extremes_were_made(self) -> None:
        tracker = WindowRange()
        bars = [
            make_bar(2, 10, 12, 9, 11, timeframe=Timeframe.H1),
            make_bar(3, 11, 15, 10, 14, timeframe=Timeframe.H1),  # 最高
            make_bar(4, 14, 15, 7, 8, timeframe=Timeframe.H1),  # 最低；高點與前一根相同
        ]

        (completed,) = [found for bar in bars for found in tracker.update(bar, WINDOW)]

        assert (completed.open, completed.close) == (10, 8)
        # 相同的極值以先出現的那一根為準
        assert completed.high_time == bar_time(3, timeframe=Timeframe.H1)
        assert completed.low_time == bar_time(4, timeframe=Timeframe.H1)

    def test_next_window_starts_cleanly_after_an_unreported_one(self) -> None:
        tracker = WindowRange()
        second_window = Window(WINDOW.end, bar_time(7, timeframe=Timeframe.H1))
        tracker.update(hourly(3, 50, 40), WINDOW)  # 第一個視窗缺開頭

        tracker.update(hourly(5, 11, 10), second_window)
        (completed,) = tracker.update(hourly(6, 12, 9), second_window)

        assert (completed.high, completed.low) == (12, 9)
        assert (completed.start, completed.confirmed_at) == (second_window.start, second_window.end)


class TestSessionTracker:
    # 2026-03-02 紐約仍是 EST：london = 07:00–10:00 UTC，silver_bullet_london = 08:00–09:00 UTC

    def test_active_sessions_at_a_moment(self) -> None:
        tracker = SessionTracker(SessionConfig())

        assert tracker.active(utc(2026, 3, 2, 8, 30)) == (
            "london",
            "london_killzone",
            "silver_bullet_london",
        )
        assert tracker.active(utc(2026, 3, 2, 11)) == ()

    def test_session_range_is_reported_when_the_session_ends(self) -> None:
        tracker = SessionTracker(SessionConfig(sessions=(LONDON,)))
        rows = {6: (200, 1), 7: (105, 100), 8: (108, 101), 9: (107, 99), 10: (300, 2)}

        results = {
            index: tracker.update(hourly(index, high, low)) for index, (high, low) in rows.items()
        }

        assert [index for index, found in results.items() if found] == [9]
        (session,) = results[9]
        assert (session.name, session.high, session.low) == ("london", 108, 99)
        assert (session.start, session.end) == (utc(2026, 3, 2, 7), utc(2026, 3, 2, 10))
        assert session.confirmed_at == utc(2026, 3, 2, 10)

    def test_unknown_timezone_is_rejected_when_the_session_is_defined(self) -> None:
        with pytest.raises(ValueError, match="時區"):
            SessionDefinition("mars", "Mars/Olympus", time(1, 0), time(2, 0))


class TestPeriodWindow:
    NEW_YORK_ZONE = ZoneInfo(NEW_YORK)

    def test_day_week_and_month_in_utc(self) -> None:
        moment = utc(2026, 3, 11, 15, 30)  # 星期三
        zone = ZoneInfo("UTC")

        assert period_window("day", moment, zone) == Window(utc(2026, 3, 11), utc(2026, 3, 12))
        assert period_window("week", moment, zone) == Window(utc(2026, 3, 9), utc(2026, 3, 16))
        assert period_window("month", moment, zone) == Window(utc(2026, 3, 1), utc(2026, 4, 1))

    def test_day_that_loses_an_hour_to_daylight_saving_time(self) -> None:
        # 2026-03-08 紐約進入夏令時間：這一天只有 23 小時
        window = period_window("day", utc(2026, 3, 8, 12), self.NEW_YORK_ZONE)

        assert window == Window(utc(2026, 3, 8, 5), utc(2026, 3, 9, 4))


class TestOpeningPrices:
    MIDNIGHT = OpenDefinition("midnight_open", NEW_YORK, time(0, 0))
    DAILY = OpenDefinition("daily_open", "UTC", time(0, 0))

    def opens(self, bars: list) -> dict[int, list[tuple[str, float]]]:
        tracker = OpeningPrices(SessionConfig(opens=(self.MIDNIGHT, self.DAILY)))
        found = {index: tracker.update(bar) for index, bar in enumerate(bars)}
        return {
            index: [(item.name, item.price) for item in items]
            for index, items in found.items()
            if items
        }

    def test_open_is_the_opening_price_of_the_bar_that_starts_at_that_time(self) -> None:
        # 2026-03-02（冬令時間）：紐約午夜 = 05:00 UTC
        bars = [
            make_bar(i, 100 + i, 110 + i, 90 + i, 105 + i, timeframe=Timeframe.H1) for i in range(8)
        ]

        assert self.opens(bars) == {0: [("daily_open", 100)], 5: [("midnight_open", 105)]}

    def test_open_is_known_when_its_bar_closes(self) -> None:
        tracker = OpeningPrices(SessionConfig(opens=(self.DAILY,)))
        bar = make_bar(0, 100, 110, 90, 105, timeframe=Timeframe.H1)

        (found,) = tracker.update(bar)

        assert (found.time, found.confirmed_at) == (bar.open_time, bar.close_time)

    def test_midnight_open_moves_with_daylight_saving_time(self) -> None:
        # 2026-03-09（夏令時間）：紐約午夜 = 04:00 UTC
        start = utc(2026, 3, 9)
        bars = [
            make_bar(i, 100 + i, 110 + i, 90 + i, 105 + i, timeframe=Timeframe.H1, start=start)
            for i in range(8)
        ]

        assert self.opens(bars)[4] == [("midnight_open", 104)]

    def test_no_open_when_no_bar_starts_at_that_time(self) -> None:
        # 4H K 線在冬令時間對不上紐約午夜（05:00 UTC）
        bars = [make_bar(i, 100, 110, 90, 105, timeframe=Timeframe.H4) for i in range(6)]

        assert self.opens(bars) == {0: [("daily_open", 100)]}

    def test_latest_open_is_remembered(self) -> None:
        tracker = OpeningPrices(SessionConfig(opens=(self.DAILY,)))
        for i in range(30):
            tracker.update(make_bar(i, 100 + i, 110 + i, 90 + i, 105 + i, timeframe=Timeframe.H1))

        assert tracker.latest["daily_open"].price == 124  # 第二天 00:00 的那一根
        assert "midnight_open" not in tracker.latest

    def test_open_stays_current_until_the_next_one_is_due(self) -> None:
        tracker = OpeningPrices(SessionConfig(opens=(self.DAILY,)))
        bars = [
            make_bar(i, 100 + i, 110 + i, 90 + i, 105 + i, timeframe=Timeframe.H1)
            for i in range(24)
        ]
        for bar in bars:
            tracker.update(bar)

        current = tracker.current(bars[-1].open_time)  # 當天 23:00

        assert current["daily_open"].price == 100

    def test_open_is_not_current_once_the_next_one_was_due_without_a_bar(self) -> None:
        # 隔天 00:00 的那一根缺漏：昨天的開盤價不可以當成今天的
        tracker = OpeningPrices(SessionConfig(opens=(self.DAILY,)))
        bars = [
            make_bar(i, 100 + i, 110 + i, 90 + i, 105 + i, timeframe=Timeframe.H1)
            for i in range(27)
            if i != 24
        ]
        for bar in bars:
            tracker.update(bar)

        assert tracker.latest["daily_open"].price == 100  # 仍然記得昨天的
        assert tracker.current(bars[-1].open_time) == {}

    def test_midnight_open_on_4h_bars_stops_being_current_when_winter_time_starts(self) -> None:
        # 2026-11-01 06:00 UTC 起是冬令時間：紐約午夜從 04:00 UTC 變成 05:00 UTC，4H K 線對不上
        tracker = OpeningPrices(SessionConfig(opens=(self.MIDNIGHT,)))
        bars = [
            make_bar(
                i,
                100 + i,
                110 + i,
                90 + i,
                105 + i,
                timeframe=Timeframe.H4,
                start=utc(2026, 10, 31),
            )
            for i in range(15)
        ]

        is_current = []
        for bar in bars:
            tracker.update(bar)
            is_current.append("midnight_open" in tracker.current(bar.open_time))

        # 第 1 根（10/31 04:00）起有午夜開盤價；第 13 根（11/2 04:00 UTC = 紐約 11/1 23:00）時
        # 11/1 的仍是目前這一個；第 14 根（11/2 08:00 UTC）時 11/2 的午夜已經過了卻沒有 K 線
        assert is_current == [False] + [True] * 13 + [False]

    def test_open_at_a_local_time_skipped_by_daylight_saving_keeps_the_previous_one(self) -> None:
        # 2026-03-08 紐約 02:00 直接跳到 03:00：那一天沒有 02:30，前一天的仍是最近一次
        half_past_two = OpenDefinition("early_open", NEW_YORK, time(2, 30))
        tracker = OpeningPrices(SessionConfig(opens=(half_past_two,)))
        bars = [
            make_bar(
                i, 100 + i, 110 + i, 90 + i, 105 + i, timeframe=Timeframe.M15, start=utc(2026, 3, 7)
            )
            for i in range(96 * 2)
        ]
        for bar in bars:
            tracker.update(bar)

        current = tracker.current(bars[-1].open_time)

        assert current["early_open"].time == utc(2026, 3, 7, 7, 30)  # 3/7 02:30 EST

    def test_unknown_timezone_is_rejected_when_the_open_is_defined(self) -> None:
        with pytest.raises(ValueError, match="時區"):
            OpenDefinition("mars_open", "Mars/Olympus", time(0, 0))

    def test_open_names_must_be_unique(self) -> None:
        with pytest.raises(ValueError, match="名稱"):
            SessionConfig(opens=(self.DAILY, self.DAILY))


def swing(kind: SwingKind, price: float, index: int, scope: Scope = Scope.EXTERNAL) -> SwingPoint:
    return SwingPoint(kind, scope, price, bar_time(index), close_time(index + 5), None)


def bullish_range() -> DealingRange:
    return DealingRange(100.0, bar_time(1), 120.0, bar_time(8), Direction.BULLISH, close_time(13))


def bearish_range() -> DealingRange:
    return DealingRange(100.0, bar_time(8), 120.0, bar_time(1), Direction.BEARISH, close_time(13))


class TestPremiumDiscount:
    CONFIG = PremiumDiscountConfig()

    def test_position_is_measured_from_the_low_of_the_range(self) -> None:
        dealing_range = bullish_range()

        assert range_position(dealing_range, 100.0) == 0.0
        assert range_position(dealing_range, 105.0) == pytest.approx(0.25)
        assert range_position(dealing_range, 125.0) == pytest.approx(1.25)  # 已離開區間

    @pytest.mark.parametrize(
        ("price", "expected"),
        [
            (105.0, PriceZone.DISCOUNT),
            (110.0, PriceZone.EQUILIBRIUM),
            (115.0, PriceZone.PREMIUM),
            (125.0, PriceZone.PREMIUM),
            (95.0, PriceZone.DISCOUNT),
        ],
    )
    def test_price_zone_is_split_at_the_equilibrium(
        self, price: float, expected: PriceZone
    ) -> None:
        assert price_zone(bullish_range(), price) is expected

    def test_ote_of_a_bullish_leg_is_a_retracement_down_from_the_high(self) -> None:
        top, bottom = ote_bounds(bullish_range(), self.CONFIG)

        assert (top, bottom) == (
            pytest.approx(107.6),
            pytest.approx(104.2),
        )  # 120 − 20 × 0.62 / 0.79
        assert is_in_ote(bullish_range(), 106.0, self.CONFIG)
        assert not is_in_ote(bullish_range(), 108.0, self.CONFIG)

    def test_ote_of_a_bearish_leg_is_a_retracement_up_from_the_low(self) -> None:
        top, bottom = ote_bounds(bearish_range(), self.CONFIG)

        assert (top, bottom) == (
            pytest.approx(115.8),
            pytest.approx(112.4),
        )  # 100 + 20 × 0.79 / 0.62
        assert is_in_ote(bearish_range(), 114.0, self.CONFIG)
        assert not is_in_ote(bearish_range(), 112.0, self.CONFIG)


class TestDealingRangeTracker:
    def test_range_needs_both_a_swing_high_and_a_swing_low(self) -> None:
        tracker = DealingRangeTracker(PremiumDiscountConfig())

        assert tracker.on_swing(swing(SwingKind.LOW, 100.0, 1)) is None
        assert tracker.current is None

    def test_low_before_high_is_a_bullish_leg(self) -> None:
        tracker = DealingRangeTracker(PremiumDiscountConfig())
        tracker.on_swing(swing(SwingKind.LOW, 100.0, 1))

        event = tracker.on_swing(swing(SwingKind.HIGH, 120.0, 8))

        assert event is not None and event.type is EventType.DEALING_RANGE
        assert tracker.current == DealingRange(
            100.0, bar_time(1), 120.0, bar_time(8), Direction.BULLISH, close_time(13)
        )
        assert event.confirmed_at == close_time(13)

    def test_high_before_low_is_a_bearish_leg(self) -> None:
        tracker = DealingRangeTracker(PremiumDiscountConfig())
        tracker.on_swing(swing(SwingKind.HIGH, 120.0, 1))
        tracker.on_swing(swing(SwingKind.LOW, 100.0, 8))

        assert tracker.current is not None and tracker.current.direction is Direction.BEARISH

    def test_new_swing_replaces_the_matching_end_of_the_range(self) -> None:
        tracker = DealingRangeTracker(PremiumDiscountConfig())
        tracker.on_swing(swing(SwingKind.LOW, 100.0, 1))
        tracker.on_swing(swing(SwingKind.HIGH, 120.0, 8))

        tracker.on_swing(swing(SwingKind.LOW, 110.0, 15))

        current = tracker.current
        assert current is not None
        assert (current.low, current.high, current.direction) == (110.0, 120.0, Direction.BEARISH)

    def test_swings_that_do_not_form_a_valid_range_clear_it(self) -> None:
        tracker = DealingRangeTracker(PremiumDiscountConfig())
        tracker.on_swing(swing(SwingKind.HIGH, 120.0, 1))

        event = tracker.on_swing(swing(SwingKind.LOW, 125.0, 8))  # 低點在高點之上

        assert event is None
        assert tracker.current is None

    def test_swings_of_another_scope_are_ignored(self) -> None:
        tracker = DealingRangeTracker(PremiumDiscountConfig(scope="external"))
        tracker.on_swing(swing(SwingKind.LOW, 100.0, 1))

        event = tracker.on_swing(swing(SwingKind.HIGH, 120.0, 8, Scope.INTERNAL))

        assert event is None and tracker.current is None


class TestPeriodDealingRange:
    """Dealing Range 也可以取自「剛結束的那一日 / 週 / 月」的高低點。"""

    DAY = PremiumDiscountConfig(source="day")

    def feed(
        self, bars: list, config: PremiumDiscountConfig = DAY
    ) -> tuple[list, DealingRangeTracker]:
        tracker = DealingRangeTracker(config)
        return [tracker.on_bar(bar) for bar in bars], tracker

    def test_completed_day_becomes_the_dealing_range(self) -> None:
        rows = [(101, 99), (104, 100), (103, 96), (102, 98), (101, 99), (100, 98)]
        bars = [
            make_bar(i, low, high, low, high, timeframe=Timeframe.H4)
            for i, (high, low) in enumerate(rows)
        ]

        events, tracker = self.feed(bars)

        assert [index for index, event in enumerate(events) if event] == [5]
        assert events[5].type is EventType.DEALING_RANGE
        assert tracker.current == DealingRange(
            low=96,
            low_time=bar_time(2, timeframe=Timeframe.H4),
            high=104,
            high_time=bar_time(1, timeframe=Timeframe.H4),
            direction=Direction.BEARISH,  # 高點在前
            confirmed_at=utc(2026, 3, 3),
        )

    def test_swings_do_not_change_a_period_based_range(self) -> None:
        tracker = DealingRangeTracker(self.DAY)

        assert tracker.on_swing(swing(SwingKind.LOW, 100.0, 1)) is None
        assert tracker.on_swing(swing(SwingKind.HIGH, 120.0, 8)) is None
        assert tracker.current is None

    def test_bars_do_not_change_a_swing_based_range(self) -> None:
        bars = [make_bar(i, 99, 101, 98, 100, timeframe=Timeframe.H4) for i in range(8)]

        events, tracker = self.feed(bars, PremiumDiscountConfig())

        assert events == [None] * 8
        assert tracker.current is None

    @pytest.mark.parametrize(
        ("open_", "close", "expected"),
        [(100, 108, Direction.BULLISH), (108, 100, Direction.BEARISH)],
    )
    def test_single_bar_period_takes_its_direction_from_the_candle(
        self, open_: float, close: float, expected: Direction
    ) -> None:
        # 日線看「前一日」：高低點出現在同一根 K 線，先後順序無從得知，以收盤相對開盤的方向為準
        daily = make_bar(0, open_, 110, 95, close, timeframe=Timeframe.D1)

        _, tracker = self.feed([daily])

        assert tracker.current is not None and tracker.current.direction is expected

    def test_flat_period_gives_no_range(self) -> None:
        daily = make_bar(0, 100, 100, 100, 100, timeframe=Timeframe.D1)

        events, tracker = self.feed([daily])

        assert events == [None]
        assert tracker.current is None

    def test_period_boundary_uses_the_configured_timezone(self) -> None:
        # 紐約的一天（冬令時間）= 05:00 UTC 到隔天 05:00 UTC；資料從 UTC 午夜開始，前 5 根不完整
        config = PremiumDiscountConfig(source="day", timezone=NEW_YORK)
        bars = [make_bar(i, 100, 101 + i, 99, 100, timeframe=Timeframe.H1) for i in range(30)]

        events, _ = self.feed(bars, config)

        assert [index for index, event in enumerate(events) if event] == [28]
        assert events[28].confirmed_at == utc(2026, 3, 3, 5)
