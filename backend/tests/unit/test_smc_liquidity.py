"""流動性價位、Raid / Sweep，以及前一日 / 週 / 月高低點的測試。"""

import random
from datetime import UTC, datetime

import pytest

from app.core.timeframes import Timeframe
from app.modules.smc.config import LiquidityConfig
from app.modules.smc.engine import SmcEngine
from app.modules.smc.liquidity import LiquidityBook, PeriodLevels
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
    SwingLabel,
    SwingPoint,
)
from tests.fixtures.bars import bar_time, close_time, make_bar, random_walk_bars

pytestmark = pytest.mark.unit


def swing(
    kind: SwingKind,
    price: float,
    index: int,
    *,
    confirmed: int | None = None,
    scope: Scope = Scope.EXTERNAL,
) -> SwingPoint:
    confirmed_index = index + 2 if confirmed is None else confirmed
    label = SwingLabel.HH if kind is SwingKind.HIGH else SwingLabel.LL
    return SwingPoint(kind, scope, price, bar_time(index), close_time(confirmed_index), label)


def book_with(config: LiquidityConfig, kind: SwingKind = SwingKind.HIGH) -> LiquidityBook:
    """一本只有一個價位的簿子：高點 110（Buy-side）或低點 90（Sell-side），第 3 根收盤時建立。"""
    book = LiquidityBook(config)
    book.add_swing(swing(kind, 110.0 if kind is SwingKind.HIGH else 90.0, 1), atr=None)
    return book


def book_with_high(price: float = 110.0, *, reclaim_window: int = 1) -> LiquidityBook:
    """一本只有一個 Buy-side 價位的簿子；該價位在第 3 根 K 線收盤時建立。"""
    book = LiquidityBook(LiquidityConfig(reclaim_window=reclaim_window))
    book.add_swing(swing(SwingKind.HIGH, price, 1), atr=None)
    return book


def types_of(events: list[EngineEvent]) -> list[EventType]:
    return [event.type for event in events]


def levels_of(events: list[EngineEvent]) -> list[LiquidityLevel]:
    return [event.subject for event in events if isinstance(event.subject, LiquidityLevel)]


class TestLiquidityLevels:
    def test_swing_high_becomes_buy_side_liquidity(self) -> None:
        book = LiquidityBook(LiquidityConfig())

        events = book.add_swing(swing(SwingKind.HIGH, 110.0, 1), atr=1.0)

        (level,) = levels_of(events)
        assert types_of(events) == [EventType.LIQUIDITY_CREATED]
        assert (level.side, level.kind, level.price) == (
            LiquiditySide.BUY_SIDE,
            LiquidityKind.SWING,
            110.0,
        )
        assert (level.time, level.created_at) == (bar_time(1), close_time(3))
        assert (level.label, level.status) == ("HH", LiquidityStatus.INTACT)

    def test_swing_low_becomes_sell_side_liquidity(self) -> None:
        book = LiquidityBook(LiquidityConfig())

        (level,) = levels_of(book.add_swing(swing(SwingKind.LOW, 90.0, 1), atr=1.0))

        assert (level.side, level.label) == (LiquiditySide.SELL_SIDE, "LL")


class TestRaidAndSweep:
    def test_closing_beyond_the_level_is_a_raid_but_not_a_sweep(self) -> None:
        book = book_with_high(110.0)

        events = book.update(make_bar(5, 109.0, 111.0, 108.5, 110.5))

        assert types_of(events) == [EventType.LIQUIDITY_RAID]
        (level,) = book.levels()
        assert level.status is LiquidityStatus.RAIDED
        assert (level.raided_at, level.swept_at) == (close_time(5), None)

    def test_wicking_beyond_and_closing_back_inside_is_a_sweep(self) -> None:
        book = book_with_high(110.0)

        events = book.update(make_bar(5, 109.0, 111.0, 108.5, 109.5))

        assert types_of(events) == [EventType.LIQUIDITY_RAID, EventType.LIQUIDITY_SWEEP]
        (level,) = book.levels()
        assert level.status is LiquidityStatus.SWEPT
        assert (level.raided_at, level.swept_at) == (close_time(5), close_time(5))

    def test_sell_side_level_is_swept_from_below(self) -> None:
        book = LiquidityBook(LiquidityConfig())
        book.add_swing(swing(SwingKind.LOW, 90.0, 1), atr=None)

        events = book.update(make_bar(5, 91.0, 91.5, 89.0, 90.5))

        assert types_of(events) == [EventType.LIQUIDITY_RAID, EventType.LIQUIDITY_SWEEP]

    def test_touching_the_level_exactly_does_not_take_it(self) -> None:
        book = book_with_high(110.0)

        touched = book.update(make_bar(5, 109.0, 110.0, 108.5, 109.5))
        exceeded = book.update(make_bar(6, 109.5, 110.1, 109.0, 109.8))

        assert touched == []
        assert types_of(exceeded) == [EventType.LIQUIDITY_RAID, EventType.LIQUIDITY_SWEEP]

    def test_level_cannot_be_taken_by_a_bar_that_opened_before_it_existed(self) -> None:
        book = book_with_high(110.0)  # 第 3 根收盤時才建立

        during = book.update(make_bar(3, 109.0, 111.0, 108.5, 109.5))
        after = book.update(make_bar(4, 109.5, 111.0, 109.0, 110.5))

        assert during == []
        assert types_of(after) == [EventType.LIQUIDITY_RAID]

    def test_each_level_is_taken_only_once(self) -> None:
        book = book_with_high(110.0)
        book.update(make_bar(5, 109.0, 111.0, 108.5, 110.5))

        again = book.update(make_bar(6, 110.5, 112.0, 110.2, 111.5))

        assert again == []

    def test_one_bar_can_take_several_levels(self) -> None:
        book = LiquidityBook(LiquidityConfig())
        book.add_swing(swing(SwingKind.HIGH, 110.0, 1), atr=None)
        book.add_swing(swing(SwingKind.HIGH, 112.0, 2), atr=None)
        book.add_swing(swing(SwingKind.HIGH, 120.0, 3), atr=None)

        events = book.update(make_bar(8, 109.0, 113.0, 108.5, 111.0))

        raided = [e.subject.price for e in events if e.type is EventType.LIQUIDITY_RAID]
        swept = [e.subject.price for e in events if e.type is EventType.LIQUIDITY_SWEEP]
        assert raided == [110.0, 112.0]
        assert swept == [112.0]  # 收盤 111 回到 112 之下，但仍在 110 之上
        assert [level.price for level in book.intact_levels()] == [120.0]

    def test_last_raid_time_is_tracked_per_side(self) -> None:
        book = book_with_high(110.0)

        book.update(make_bar(5, 109.0, 111.0, 108.5, 109.5))

        assert book.last_raid_time(LiquiditySide.BUY_SIDE) == close_time(5)
        assert book.last_raid_time(LiquiditySide.SELL_SIDE) is None


class TestReclaimWindow:
    def test_reclaim_on_the_next_bar_counts_when_the_window_allows_it(self) -> None:
        book = book_with_high(110.0, reclaim_window=2)

        first = book.update(make_bar(5, 109.0, 111.0, 108.5, 110.5))
        second = book.update(make_bar(6, 110.5, 110.8, 109.0, 109.2))

        assert types_of(first) == [EventType.LIQUIDITY_RAID]
        assert types_of(second) == [EventType.LIQUIDITY_SWEEP]
        (level,) = book.levels()
        assert (level.raided_at, level.swept_at) == (close_time(5), close_time(6))

    def test_reclaim_after_the_window_stays_a_raid(self) -> None:
        book = book_with_high(110.0, reclaim_window=2)
        book.update(make_bar(5, 109.0, 111.0, 108.5, 110.5))
        book.update(make_bar(6, 110.5, 111.5, 110.2, 111.0))  # 仍在價位之上

        late = book.update(make_bar(7, 111.0, 111.2, 109.0, 109.5))

        assert late == []
        assert book.levels()[0].status is LiquidityStatus.RAIDED

    def test_default_window_only_looks_at_the_raiding_bar(self) -> None:
        book = book_with_high(110.0)
        book.update(make_bar(5, 109.0, 111.0, 108.5, 110.5))

        next_bar = book.update(make_bar(6, 110.5, 110.8, 109.0, 109.2))

        assert next_bar == []


class TestSweepOptions:
    """Sweep 的判定條件都可以調整：要不要越過、要不要收回、接不接受單純的影線、要不要後續的 MSS。"""

    WICK = (4, 109.0, 112.0, 108.5, 109.0)  # 影線越過 110，收盤回到下方
    CLOSE_BEYOND = (4, 109.0, 112.0, 108.5, 111.0)  # 收盤站上 110
    BACK_INSIDE = (5, 111.0, 111.2, 108.0, 109.0)  # 下一根收回 110 之下

    def test_touching_the_level_can_be_configured_to_take_it(self) -> None:
        touching = make_bar(4, 109.0, 110.0, 108.5, 109.0)

        strict = book_with(LiquidityConfig()).update(touching)
        on_touch = book_with(LiquidityConfig(raid_on_touch=True)).update(touching)

        assert strict == []
        assert types_of(on_touch) == [EventType.LIQUIDITY_RAID, EventType.LIQUIDITY_SWEEP]

    def test_without_the_reclaim_requirement_trading_through_is_already_a_sweep(self) -> None:
        book = book_with(LiquidityConfig(sweep_requires_reclaim=False))

        events = book.update(make_bar(*self.CLOSE_BEYOND))

        assert types_of(events) == [EventType.LIQUIDITY_RAID, EventType.LIQUIDITY_SWEEP]

    def test_wick_only_reclaim_can_be_disallowed(self) -> None:
        book = book_with(LiquidityConfig(allow_wick_sweep=False, reclaim_window=3))

        first = book.update(make_bar(*self.WICK))
        later = book.update(make_bar(5, 109.0, 109.5, 107.0, 108.0))

        assert types_of(first) == [EventType.LIQUIDITY_RAID]
        assert later == []
        assert book.levels()[0].status is LiquidityStatus.RAIDED

    def test_close_beyond_followed_by_a_close_back_is_a_sweep_without_wick_sweeps(self) -> None:
        book = book_with(LiquidityConfig(allow_wick_sweep=False, reclaim_window=3))

        first = book.update(make_bar(*self.CLOSE_BEYOND))
        second = book.update(make_bar(*self.BACK_INSIDE))

        assert types_of(first) == [EventType.LIQUIDITY_RAID]
        assert types_of(second) == [EventType.LIQUIDITY_SWEEP]
        assert second[0].subject.swept_at == close_time(5)

    def test_disallowing_wick_sweeps_needs_a_reclaim_window_longer_than_one_bar(self) -> None:
        with pytest.raises(ValueError, match="reclaim_window"):
            LiquidityConfig(allow_wick_sweep=False, reclaim_window=1)

    def test_sweep_can_wait_for_a_market_structure_shift(self) -> None:
        book = book_with(LiquidityConfig(sweep_requires_mss=True, sweep_mss_window=3))
        reclaim_bar, shift_bar = make_bar(*self.WICK), make_bar(5, 109.0, 109.5, 105.0, 105.5)

        on_reclaim = book.update(reclaim_bar)
        book.update(shift_bar)
        on_shift = book.on_mss(Direction.BEARISH, shift_bar)

        assert types_of(on_reclaim) == [EventType.LIQUIDITY_RAID]  # 收回了，但還不算 Sweep
        assert types_of(on_shift) == [EventType.LIQUIDITY_SWEEP]
        swept = on_shift[0].subject
        assert (swept.status, swept.raided_at, swept.swept_at) == (
            LiquidityStatus.SWEPT,
            close_time(4),
            close_time(5),
        )

    def test_shift_on_the_reclaiming_bar_itself_counts(self) -> None:
        book = book_with(LiquidityConfig(sweep_requires_mss=True, sweep_mss_window=1))
        bar = make_bar(*self.WICK)
        book.update(bar)

        assert types_of(book.on_mss(Direction.BEARISH, bar)) == [EventType.LIQUIDITY_SWEEP]

    def test_shift_in_the_same_direction_as_the_raid_does_not_confirm_it(self) -> None:
        # 取走上方流動性之後要的是「向下」的 MSS
        book = book_with(LiquidityConfig(sweep_requires_mss=True))
        bar = make_bar(*self.WICK)
        book.update(bar)

        assert book.on_mss(Direction.BULLISH, bar) == []

    def test_shift_after_the_window_does_not_confirm_the_sweep(self) -> None:
        book = book_with(LiquidityConfig(sweep_requires_mss=True, sweep_mss_window=2))
        book.update(make_bar(*self.WICK))  # 第 4 根收回：第 4、5 根之內要出現 MSS
        book.update(make_bar(5, 109.0, 109.5, 108.0, 108.5))
        late = make_bar(6, 108.5, 109.0, 105.0, 105.5)
        book.update(late)

        assert book.on_mss(Direction.BEARISH, late) == []
        assert book.levels()[0].status is LiquidityStatus.RAIDED

    def test_sell_side_sweep_is_confirmed_by_a_bullish_shift(self) -> None:
        book = book_with(LiquidityConfig(sweep_requires_mss=True), SwingKind.LOW)
        bar = make_bar(4, 91.0, 91.5, 88.0, 91.0)  # 影線跌破 90 後收回
        book.update(bar)

        assert types_of(book.on_mss(Direction.BULLISH, bar)) == [EventType.LIQUIDITY_SWEEP]

    def test_shift_without_any_waiting_level_reports_nothing(self) -> None:
        book = book_with(LiquidityConfig())

        assert book.on_mss(Direction.BEARISH, make_bar(*self.WICK)) == []


class TestScopeAndBounds:
    def test_swing_level_keeps_the_scope_of_its_swing(self) -> None:
        book = LiquidityBook(LiquidityConfig())

        (internal,) = levels_of(
            book.add_swing(swing(SwingKind.HIGH, 110.0, 1, scope=Scope.INTERNAL), atr=1.0)
        )
        (external,) = levels_of(book.add_swing(swing(SwingKind.LOW, 90.0, 2), atr=1.0))

        assert (internal.scope, external.scope) == (Scope.INTERNAL, Scope.EXTERNAL)

    def test_single_price_level_has_no_width(self) -> None:
        book = LiquidityBook(LiquidityConfig())

        (level,) = levels_of(book.add_swing(swing(SwingKind.HIGH, 110.0, 1), atr=1.0))

        assert (level.upper, level.lower) == (110.0, 110.0)

    def test_equal_highs_span_from_the_lowest_to_the_highest_touch(self) -> None:
        book = LiquidityBook(LiquidityConfig(equal_tolerance_atr=0.1))
        book.add_swing(swing(SwingKind.HIGH, 110.0, 1), atr=1.0)
        book.add_swing(swing(SwingKind.HIGH, 110.05, 6), atr=1.0)

        events = book.add_swing(swing(SwingKind.HIGH, 109.98, 11), atr=1.0)

        equal = levels_of(events)[-1]
        assert (equal.kind, equal.touches, equal.scope) == (LiquidityKind.EQUAL, 3, Scope.EXTERNAL)
        assert equal.price == 110.05  # 要越過最高的那一個，才算取走整組
        assert (equal.upper, equal.lower) == (110.05, 109.98)

    def test_equal_lows_span_upwards_from_the_lowest_touch(self) -> None:
        book = LiquidityBook(LiquidityConfig(equal_tolerance_atr=0.1))
        book.add_swing(swing(SwingKind.LOW, 90.0, 1), atr=1.0)

        equal = levels_of(book.add_swing(swing(SwingKind.LOW, 90.04, 6), atr=1.0))[-1]

        assert equal.price == 90.0
        assert (equal.upper, equal.lower) == (90.04, 90.0)

    def test_same_pivot_seen_by_both_scopes_is_not_an_equal_high(self) -> None:
        # 外部 Swing 一定也是內部 Swing：同一個高點會先後以兩個層級登記，但那不是 Equal Highs
        book = LiquidityBook(LiquidityConfig(equal_tolerance_atr=0.1))
        book.add_swing(swing(SwingKind.HIGH, 110.0, 1, scope=Scope.INTERNAL), atr=1.0)

        events = book.add_swing(swing(SwingKind.HIGH, 110.0, 1, confirmed=6), atr=1.0)

        assert [level.kind for level in levels_of(events)] == [LiquidityKind.SWING]

    def test_period_levels_have_no_scope(self) -> None:
        book = LiquidityBook(LiquidityConfig())

        event = book.add_level(
            LiquiditySide.BUY_SIDE,
            LiquidityKind.PREVIOUS_DAY,
            120.0,
            time=bar_time(0),
            created_at=close_time(0),
        )

        assert event.subject.scope is None


class TestEqualHighsAndLows:
    def test_second_swing_within_tolerance_creates_an_equal_level(self) -> None:
        book = LiquidityBook(LiquidityConfig(equal_tolerance_atr=0.1))
        book.add_swing(swing(SwingKind.HIGH, 110.0, 1), atr=2.0)

        events = book.add_swing(swing(SwingKind.HIGH, 110.15, 8), atr=2.0)  # 容許 0.2

        swing_level, equal_level = levels_of(events)
        assert swing_level.kind is LiquidityKind.SWING
        assert equal_level.kind is LiquidityKind.EQUAL
        assert equal_level.price == 110.15  # 取較高者：兩個高點都被越過才算取走
        assert (equal_level.touches, equal_level.label) == (2, "EQH×2")
        assert (equal_level.time, equal_level.created_at) == (bar_time(1), close_time(10))

    def test_equal_lows_use_the_lower_price(self) -> None:
        book = LiquidityBook(LiquidityConfig(equal_tolerance_atr=0.1))
        book.add_swing(swing(SwingKind.LOW, 90.0, 1), atr=2.0)

        _, equal_level = levels_of(book.add_swing(swing(SwingKind.LOW, 89.9, 8), atr=2.0))

        assert (equal_level.price, equal_level.label) == (89.9, "EQL×2")

    def test_third_touch_extends_the_existing_equal_level(self) -> None:
        book = LiquidityBook(LiquidityConfig(equal_tolerance_atr=0.1))
        book.add_swing(swing(SwingKind.HIGH, 110.0, 1), atr=2.0)
        book.add_swing(swing(SwingKind.HIGH, 110.15, 8), atr=2.0)

        _, equal_level = levels_of(book.add_swing(swing(SwingKind.HIGH, 110.1, 15), atr=2.0))

        assert (equal_level.touches, equal_level.label) == (3, "EQH×3")
        assert equal_level.price == 110.15

    def test_swing_outside_the_tolerance_is_not_equal(self) -> None:
        book = LiquidityBook(LiquidityConfig(equal_tolerance_atr=0.1))
        book.add_swing(swing(SwingKind.HIGH, 110.0, 1), atr=2.0)

        events = book.add_swing(swing(SwingKind.HIGH, 110.3, 8), atr=2.0)

        assert [level.kind for level in levels_of(events)] == [LiquidityKind.SWING]

    def test_no_equal_levels_while_the_atr_is_warming_up(self) -> None:
        book = LiquidityBook(LiquidityConfig(equal_tolerance_atr=0.1))
        book.add_swing(swing(SwingKind.HIGH, 110.0, 1), atr=None)

        events = book.add_swing(swing(SwingKind.HIGH, 110.0, 8), atr=None)

        assert [level.kind for level in levels_of(events)] == [LiquidityKind.SWING]

    def test_levels_already_taken_are_not_matched(self) -> None:
        book = LiquidityBook(LiquidityConfig(equal_tolerance_atr=0.1))
        book.add_swing(swing(SwingKind.HIGH, 110.0, 1), atr=2.0)
        book.update(make_bar(5, 109.0, 111.0, 108.5, 109.5))  # 110 已被掃過

        events = book.add_swing(swing(SwingKind.HIGH, 110.1, 8), atr=2.0)

        assert [level.kind for level in levels_of(events)] == [LiquidityKind.SWING]

    def test_highs_and_lows_are_never_matched_with_each_other(self) -> None:
        book = LiquidityBook(LiquidityConfig(equal_tolerance_atr=0.1))
        book.add_swing(swing(SwingKind.HIGH, 100.0, 1), atr=2.0)

        events = book.add_swing(swing(SwingKind.LOW, 100.0, 8), atr=2.0)

        assert [level.kind for level in levels_of(events)] == [LiquidityKind.SWING]


class ScanningBook(LiquidityBook):
    """對照組：逐一檢查每一個價位來找 Equal 的對象——最直接、也最慢的做法。"""

    def _closest_equal(
        self, side: LiquiditySide, scope: Scope, price: float, atr: float | None
    ) -> LiquidityLevel | None:
        if atr is None or atr <= 0:
            return None
        tolerance = self._config.equal_tolerance_atr * atr
        candidates = [
            level
            for level in self.levels()
            if level.side is side
            and level.scope is scope
            and level.status is LiquidityStatus.INTACT
            and level.kind in (LiquidityKind.SWING, LiquidityKind.EQUAL)
            and abs(level.price - price) <= tolerance
        ]
        if not candidates:
            return None
        return max(candidates, key=lambda level: (level.touches, -abs(level.price - price)))


class TestChoosingTheEqualLevel:
    def test_among_equally_close_levels_the_earliest_one_is_matched(self) -> None:
        book = LiquidityBook(LiquidityConfig(equal_tolerance_atr=0.5))  # 容許 1.0
        book.add_swing(swing(SwingKind.HIGH, 100.0, 1), atr=2.0)
        book.add_swing(swing(SwingKind.HIGH, 102.0, 8), atr=2.0)  # 與 100 相差 2，不是 Equal

        _, equal_level = levels_of(book.add_swing(swing(SwingKind.HIGH, 101.0, 15), atr=2.0))

        assert equal_level.time == bar_time(1)  # 兩個都相差 1.0：取較早建立的 100
        assert (equal_level.price, equal_level.lower, equal_level.touches) == (101.0, 100.0, 2)

    def test_level_with_more_touches_is_matched_before_a_closer_one(self) -> None:
        book = LiquidityBook(LiquidityConfig(equal_tolerance_atr=0.5))  # 容許 1.0
        book.add_swing(swing(SwingKind.HIGH, 100.0, 1), atr=2.0)
        book.add_swing(swing(SwingKind.HIGH, 100.1, 8), atr=2.0)  # EQH×2 @ 100.1
        book.add_swing(swing(SwingKind.HIGH, 101.5, 15), atr=2.0)  # 距離 1.4，獨立的高點

        _, equal_level = levels_of(book.add_swing(swing(SwingKind.HIGH, 100.9, 22), atr=2.0))

        # 101.5 比較近（0.6），但 EQH×2 已經有兩次觸碰：延伸它而不是另起一組
        assert (equal_level.touches, equal_level.label) == (3, "EQH×3")
        assert (equal_level.price, equal_level.time) == (100.9, bar_time(1))

    @pytest.mark.parametrize("seed", [1, 2, 3])
    def test_matching_gives_the_same_levels_as_checking_every_level(self, seed: int) -> None:
        """找 Equal 對象時只看價格相近的價位；結果必須與逐一檢查全部價位完全相同。"""
        config = LiquidityConfig(equal_tolerance_atr=0.25, reclaim_window=2)
        book, reference = LiquidityBook(config), ScanningBook(config)
        randomness = random.Random(seed)
        price = 100.0
        produced: list[list[EngineEvent]] = []
        expected: list[list[EngineEvent]] = []

        for index in range(600):
            # 價格取到小數一位：容易出現距離相同、需要用先後順序決定的情況
            close = round(price + randomness.uniform(-1.5, 1.5), 1)
            high = round(max(price, close) + randomness.uniform(0.0, 1.0), 1)
            low = round(min(price, close) - randomness.uniform(0.0, 1.0), 1)
            candle = make_bar(index, price, high, low, close)
            produced.append(book.update(candle))
            expected.append(reference.update(candle))
            if randomness.random() < 0.6:
                kind = randomness.choice([SwingKind.HIGH, SwingKind.LOW])
                found = swing(
                    kind,
                    high if kind is SwingKind.HIGH else low,
                    index,
                    confirmed=index,
                    scope=randomness.choice([Scope.INTERNAL, Scope.EXTERNAL]),
                )
                atr = randomness.choice([None, 1.0, 2.0, 4.0])
                produced.append(book.add_swing(found, atr))
                expected.append(reference.add_swing(found, atr))
            price = close

        assert produced == expected
        assert book.levels() == reference.levels()
        equal_levels = [level for level in book.levels() if level.kind is LiquidityKind.EQUAL]
        taken = [level for level in book.levels() if level.status is not LiquidityStatus.INTACT]
        assert len(equal_levels) > 20 and len(taken) > 100  # 這段資料確實有東西可以比


def period_bars(
    highs_lows: list[tuple[float, float]], timeframe: Timeframe, start: datetime
) -> list[Bar]:
    return [
        make_bar(index, low, high, low, high, timeframe=timeframe, start=start)
        for index, (high, low) in enumerate(highs_lows)
    ]


def feed(tracker: PeriodLevels, book: LiquidityBook, bars: list[Bar]) -> list[list[EngineEvent]]:
    return [tracker.update(bar, book) for bar in bars]


class TestPreviousPeriodLevels:
    MONDAY = datetime(2026, 3, 2, tzinfo=UTC)

    def day_only(self, **overrides: object) -> LiquidityConfig:
        options = {"track_previous_week": False, "track_previous_month": False, **overrides}
        return LiquidityConfig(**options)  # type: ignore[arg-type]

    def test_day_levels_are_published_when_the_last_bar_of_the_day_closes(self) -> None:
        config = self.day_only()
        tracker, book = PeriodLevels(config), LiquidityBook(config)
        monday = [(101.0, 99.0)] * 6
        tuesday = [(105.0, 103.0), (108.0, 104.0), (106.0, 102.0), (107.0, 103.0)] + [
            (106.0, 104.0)
        ] * 2
        bars = period_bars(monday + tuesday, Timeframe.H4, self.MONDAY)

        per_bar = feed(tracker, book, bars)

        assert [index for index, events in enumerate(per_bar) if events] == [5, 11]
        high, low = levels_of(per_bar[11])
        assert (high.label, high.side, high.price) == ("PDH", LiquiditySide.BUY_SIDE, 108.0)
        assert (low.label, low.side, low.price) == ("PDL", LiquiditySide.SELL_SIDE, 102.0)
        assert high.kind is LiquidityKind.PREVIOUS_DAY
        tuesday_start = datetime(2026, 3, 3, tzinfo=UTC)
        wednesday_start = datetime(2026, 3, 4, tzinfo=UTC)
        assert (high.time, high.created_at) == (tuesday_start, wednesday_start)

    def test_day_level_cannot_be_taken_by_the_bar_that_completes_the_day(self) -> None:
        config = self.day_only()
        tracker, book = PeriodLevels(config), LiquidityBook(config)
        bars = period_bars([(101.0, 99.0)] * 5 + [(110.0, 99.0)], Timeframe.H4, self.MONDAY)

        events = [
            event for bar in bars for event in (*tracker.update(bar, book), *book.update(bar))
        ]

        assert types_of(events) == [EventType.LIQUIDITY_CREATED, EventType.LIQUIDITY_CREATED]

    def test_first_bar_of_the_new_day_can_already_take_the_previous_day_level(self) -> None:
        config = self.day_only()
        tracker, book = PeriodLevels(config), LiquidityBook(config)
        bars = period_bars([(105.0, 103.0)] * 6, Timeframe.H4, self.MONDAY)
        feed(tracker, book, bars)
        tuesday_open = make_bar(6, 104.0, 105.5, 103.5, 104.5, timeframe=Timeframe.H4)

        tracker.update(tuesday_open, book)
        events = book.update(tuesday_open)

        assert types_of(events) == [EventType.LIQUIDITY_RAID, EventType.LIQUIDITY_SWEEP]
        assert events[0].subject.label == "PDH"

    def test_day_with_a_missing_last_bar_is_published_late_but_dated_at_the_boundary(self) -> None:
        config = self.day_only()
        tracker, book = PeriodLevels(config), LiquidityBook(config)
        monday_without_last_bar = period_bars([(101.0, 99.0)] * 5, Timeframe.H4, self.MONDAY)
        feed(tracker, book, monday_without_last_bar)
        tuesday_open = make_bar(6, 100.0, 100.5, 99.5, 100.0, timeframe=Timeframe.H4)

        high, _ = levels_of(tracker.update(tuesday_open, book))

        assert high.created_at == datetime(2026, 3, 3, tzinfo=UTC)
        assert high.created_at <= tuesday_open.open_time

    def test_period_not_covered_from_its_start_is_not_published(self) -> None:
        config = self.day_only()
        tracker, book = PeriodLevels(config), LiquidityBook(config)
        from_midday = self.MONDAY.replace(hour=12)

        per_bar = feed(tracker, book, period_bars([(101.0, 99.0)] * 3, Timeframe.H4, from_midday))

        assert all(events == [] for events in per_bar)

    def test_day_boundary_follows_the_configured_timezone(self) -> None:
        # 2026-03-02 紐約是冬令時間（UTC-5），當地午夜 = 05:00 UTC
        config = self.day_only(period_timezone="America/New_York")
        tracker, book = PeriodLevels(config), LiquidityBook(config)
        bars = period_bars([(100.0 + i, 99.0 + i) for i in range(30)], Timeframe.H1, self.MONDAY)

        per_bar = feed(tracker, book, bars)

        # 前 5 根屬於資料不完整的紐約星期日；紐約星期一是第 5 到 28 根
        assert [index for index, events in enumerate(per_bar) if events] == [28]
        high, low = levels_of(per_bar[28])
        assert (high.price, low.price) == (128.0, 104.0)
        assert high.time == datetime(2026, 3, 2, 5, tzinfo=UTC)
        assert high.created_at == datetime(2026, 3, 3, 5, tzinfo=UTC)

    def test_day_boundary_moves_with_daylight_saving_time(self) -> None:
        # 2026-03-08 起紐約是夏令時間（UTC-4），當地午夜 = 04:00 UTC
        config = self.day_only(period_timezone="America/New_York")
        tracker, book = PeriodLevels(config), LiquidityBook(config)
        start = datetime(2026, 3, 9, tzinfo=UTC)
        bars = period_bars([(100.0 + i, 99.0 + i) for i in range(29)], Timeframe.H1, start)

        per_bar = feed(tracker, book, bars)

        assert [index for index, events in enumerate(per_bar) if events] == [27]
        assert levels_of(per_bar[27])[0].time == datetime(2026, 3, 9, 4, tzinfo=UTC)

    def test_week_levels_run_from_monday_to_sunday(self) -> None:
        config = LiquidityConfig(track_previous_day=False, track_previous_month=False)
        tracker, book = PeriodLevels(config), LiquidityBook(config)
        first_week = [(101.0, 99.0)] * 7
        second_week = [(110.0, 105.0), (118.0, 109.0), (115.0, 104.0)] + [(112.0, 108.0)] * 4
        bars = period_bars(first_week + second_week, Timeframe.D1, self.MONDAY)

        per_bar = feed(tracker, book, bars)

        assert [index for index, events in enumerate(per_bar) if events] == [6, 13]
        high, low = levels_of(per_bar[13])
        assert (high.label, high.price, low.label, low.price) == ("PWH", 118.0, "PWL", 104.0)
        assert high.kind is LiquidityKind.PREVIOUS_WEEK
        assert (high.time, high.created_at) == (
            datetime(2026, 3, 9, tzinfo=UTC),
            datetime(2026, 3, 16, tzinfo=UTC),
        )

    def test_month_levels(self) -> None:
        config = LiquidityConfig(track_previous_day=False, track_previous_week=False)
        tracker, book = PeriodLevels(config), LiquidityBook(config)
        # 03-02 起的日線：3 月 30 根（缺 03-01，不完整）、4 月 30 根
        rows = [(200.0, 190.0)] * 30 + [(100.0 + day, 90.0 + day) for day in range(30)]
        bars = period_bars(rows, Timeframe.D1, self.MONDAY)

        per_bar = feed(tracker, book, bars)

        assert [index for index, events in enumerate(per_bar) if events] == [59]
        high, low = levels_of(per_bar[59])
        assert (high.label, high.price, low.label, low.price) == ("PMH", 129.0, "PML", 90.0)
        assert (high.time, high.created_at) == (
            datetime(2026, 4, 1, tzinfo=UTC),
            datetime(2026, 5, 1, tzinfo=UTC),
        )

    def test_disabled_periods_are_not_tracked(self) -> None:
        config = LiquidityConfig(
            track_previous_day=False, track_previous_week=False, track_previous_month=False
        )
        tracker, book = PeriodLevels(config), LiquidityBook(config)
        bars = period_bars([(101.0, 99.0)] * 70, Timeframe.D1, self.MONDAY)

        per_bar = feed(tracker, book, bars)

        assert all(events == [] for events in per_bar)
        assert book.levels() == []


class TestNearestIntactLevel:
    def test_nearest_level_matches_a_scan_of_all_intact_levels(self) -> None:
        engine = SmcEngine()

        for bar in random_walk_bars(600, seed=4):
            engine.on_bar(bar)
            for side in LiquiditySide:
                intact = [level for level in engine.intact_liquidity() if level.side is side]
                nearest = engine.nearest_liquidity(side)
                if not intact:
                    assert nearest is None
                    continue
                pick = min if side is LiquiditySide.BUY_SIDE else max
                assert nearest is not None
                assert nearest.price == pick(level.price for level in intact)
