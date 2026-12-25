"""市場結構：BOS、CHoCH、MSS 的判定。每個案例的 Swing 與突破位置都可以由 K 線手算出來。"""

from collections.abc import Mapping
from typing import ClassVar

import pytest

from app.modules.smc.config import StructureConfig
from app.modules.smc.structure import StructureTracker
from app.modules.smc.swings import SwingDetector
from app.modules.smc.types import BreakKind, Direction, Scope, StructureBreak, SwingKind
from tests.fixtures.bars import bar_time, close_time, hlc_bars

pytestmark = pytest.mark.unit

Row = tuple[float, float, float]
Flags = Mapping[int, Mapping[Direction, bool]]

# (high, low, close)。Swing 以左 1 右 1 判定：
#   Swing High 12 @1（第 2 根確認）、Swing Low 9.2 @3（第 4 根確認）、
#   Swing High 14 @5（第 6 根確認）、Swing Low 11.5 @7（第 8 根確認）
#   第 4 根收盤 12.5 > 12 → 第一次向上突破；第 9 根收盤 14.5 > 14 → 第二次向上突破
UPTREND: list[Row] = [
    (10, 8, 9),
    (12, 9, 11),
    (11.5, 9.5, 10),
    (11, 9.2, 10.5),
    (13, 10, 12.5),
    (14, 12, 13.5),
    (13.8, 12.5, 13),
    (13.2, 11.5, 12),
    (12.5, 11.8, 12.2),
    (15, 12, 14.5),
]
# 接在 UPTREND 之後：第 11 根收盤 11.2 跌破最近的 Swing Low 11.5
REVERSAL: list[Row] = [(14.8, 13, 13.2), (13.5, 11, 11.2)]
# 接在 UPTREND 之後：先形成較高的 Swing Low 13 @11（第 12 根確認），
# 第 13 根收盤 12.8 只跌破它；第 14 根收盤 11.2 才跌破受保護的低點 11.5
MINOR_THEN_MAJOR: list[Row] = [
    (14.8, 13.5, 14),
    (14.5, 13, 13.4),
    (14.6, 13.2, 14.4),
    (14.5, 12.6, 12.8),
    (12.9, 11, 11.2),
]


def run(
    rows: list[Row],
    config: StructureConfig | None = None,
    *,
    scope: Scope = Scope.INTERNAL,
    displaced: Flags | None = None,
    swept: Flags | None = None,
    atr: float | None = None,
) -> tuple[list[StructureBreak], StructureTracker]:
    """依引擎的順序執行：先用既有的參考價位檢查突破，再納入這根 K 線確認的 Swing。"""
    tracker = StructureTracker(scope, config or StructureConfig())
    swings = SwingDetector(1, 1, scope)
    breaks: list[StructureBreak] = []
    for index, bar in enumerate(hlc_bars(rows)):
        breaks.extend(
            tracker.on_bar(
                bar,
                displaced=(displaced or {}).get(index, {}),
                swept=(swept or {}).get(index, {}),
                atr=atr,
            )
        )
        for swing in swings.update(bar):
            tracker.on_swing(swing)
    return breaks, tracker


def summary(breaks: list[StructureBreak]) -> list[tuple[BreakKind, Direction, float, object]]:
    return [(b.kind, b.direction, b.level, b.time) for b in breaks]


class TestBreakOfStructure:
    def test_closing_above_the_last_swing_high_is_a_bullish_bos(self) -> None:
        breaks, tracker = run(UPTREND[:5])

        assert summary(breaks) == [(BreakKind.BOS, Direction.BULLISH, 12, bar_time(4))]
        assert tracker.trend is Direction.BULLISH

    def test_break_records_when_it_became_known_and_which_swing_was_broken(self) -> None:
        (bos,), _ = run(UPTREND[:5])

        assert bos.confirmed_at == close_time(4)
        assert bos.level_time == bar_time(1)
        assert bos.trend_before is None
        assert bos.scope is Scope.INTERNAL

    def test_second_break_in_the_same_direction_is_another_bos(self) -> None:
        breaks, _ = run(UPTREND)

        assert summary(breaks) == [
            (BreakKind.BOS, Direction.BULLISH, 12, bar_time(4)),
            (BreakKind.BOS, Direction.BULLISH, 14, bar_time(9)),
        ]
        assert breaks[1].trend_before is Direction.BULLISH

    def test_a_level_is_broken_only_once(self) -> None:
        # 第 5 根收盤 13.5 仍高於已被突破的 12，不可以再回報一次
        breaks, _ = run(UPTREND[:6])

        assert len(breaks) == 1

    def test_no_break_before_any_swing_is_confirmed(self) -> None:
        breaks, tracker = run(UPTREND[:2])

        assert breaks == []
        assert tracker.trend is None


class TestBreakConfirmation:
    WICK_ONLY: ClassVar[list[Row]] = [*UPTREND[:4], (12.3, 10, 11.5)]  # 影線到 12.3，收盤 11.5 < 12

    def test_close_confirmation_ignores_a_wick_through_the_level(self) -> None:
        breaks, _ = run(self.WICK_ONLY, StructureConfig(break_confirmation="close"))

        assert breaks == []

    def test_wick_confirmation_accepts_a_wick_through_the_level(self) -> None:
        breaks, _ = run(self.WICK_ONLY, StructureConfig(break_confirmation="wick"))

        assert summary(breaks) == [(BreakKind.BOS, Direction.BULLISH, 12, bar_time(4))]

    def test_closing_exactly_at_the_level_is_not_a_break(self) -> None:
        breaks, _ = run([*UPTREND[:4], (12.0, 10, 12.0)])

        assert breaks == []

    def test_minimum_break_distance_in_atr_delays_the_break(self) -> None:
        # 第 4 根收盤 12.5 只超過 12 半個 ATR；第 5 根收盤 13.5 才超過 1 個 ATR
        breaks, _ = run(UPTREND[:6], StructureConfig(min_break_atr=1.0), atr=1.0)

        assert summary(breaks) == [(BreakKind.BOS, Direction.BULLISH, 12, bar_time(5))]

    def test_minimum_break_distance_cannot_be_checked_without_an_atr(self) -> None:
        breaks, _ = run(UPTREND, StructureConfig(min_break_atr=1.0), atr=None)

        assert breaks == []

    def test_minimum_break_distance_in_percent(self) -> None:
        # 12 的 5% 是 0.6：需要收在 12.6 以上
        breaks, _ = run(UPTREND[:6], StructureConfig(min_break_pct=5.0))

        assert summary(breaks) == [(BreakKind.BOS, Direction.BULLISH, 12, bar_time(5))]

    def test_break_can_require_a_displacement(self) -> None:
        config = StructureConfig(require_displacement=True)
        displaced = {5: {Direction.BULLISH: True}}

        breaks, _ = run(UPTREND[:6], config, displaced=displaced)

        assert summary(breaks) == [(BreakKind.BOS, Direction.BULLISH, 12, bar_time(5))]
        assert breaks[0].with_displacement is True

    def test_negative_break_distance_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="突破距離"):
            StructureConfig(min_break_atr=-0.1)


class TestChangeOfCharacter:
    def test_break_against_the_trend_is_a_choch(self) -> None:
        breaks, tracker = run(UPTREND + REVERSAL)

        assert summary(breaks)[-1] == (BreakKind.CHOCH, Direction.BEARISH, 11.5, bar_time(11))
        assert breaks[-1].trend_before is Direction.BULLISH
        assert tracker.trend is Direction.BEARISH

    def test_bos_and_choch_are_never_reported_for_the_same_break(self) -> None:
        breaks, _ = run(UPTREND + REVERSAL)

        assert [b.kind for b in breaks] == [BreakKind.BOS, BreakKind.BOS, BreakKind.CHOCH]

    def test_last_swing_reference_treats_the_most_recent_swing_low_as_the_choch_level(self) -> None:
        breaks, _ = run(UPTREND + MINOR_THEN_MAJOR, StructureConfig(choch_reference="last_swing"))

        assert summary(breaks)[-1] == (BreakKind.CHOCH, Direction.BEARISH, 13, bar_time(13))

    def test_protected_reference_waits_for_the_low_that_led_to_the_last_bos(self) -> None:
        breaks, _ = run(UPTREND + MINOR_THEN_MAJOR, StructureConfig(choch_reference="protected"))

        assert summary(breaks)[-1] == (BreakKind.CHOCH, Direction.BEARISH, 11.5, bar_time(14))
        assert len(breaks) == 3

    def test_protected_low_confirmed_on_the_breakout_bar_still_becomes_the_reference(self) -> None:
        # 第 8 根同時完成向上突破（收盤 14.4 > 14）與確認回檔低點 11.5 @7
        rows = [*UPTREND[:8], (14.6, 11.9, 14.4)]

        _, tracker = run(rows, StructureConfig(choch_reference="protected"))

        reference = tracker.reference(SwingKind.LOW)
        assert reference is not None
        assert (reference.price, reference.time) == (11.5, bar_time(7))

    def test_protected_mode_keeps_the_structural_high_when_a_lower_high_forms(self) -> None:
        # 突破後形成較低的 Swing High 14.6 @12，結構高點仍是 15 @9
        _, tracker = run(
            UPTREND + MINOR_THEN_MAJOR[:4], StructureConfig(choch_reference="protected")
        )

        reference = tracker.reference(SwingKind.HIGH)
        assert reference is not None and reference.price == 15

    def test_a_level_that_was_already_broken_is_never_reused_as_a_reference(self) -> None:
        # 跌破 11.5 @7 之後立刻 V 型反轉：第 12 根收盤 15.5 突破 15，
        # 此時還沒有新的 Swing Low 被確認，不可以把已被跌破的 11.5 再拿來當參考
        v_reversal = [*UPTREND, *REVERSAL, (16, 10.9, 15.5)]
        config = StructureConfig(choch_reference="protected")

        breaks, tracker = run(v_reversal, config)
        _, after_next_bar = run([*v_reversal, (16.5, 15, 16)], config)

        assert summary(breaks)[-1] == (BreakKind.CHOCH, Direction.BULLISH, 15, bar_time(12))
        assert tracker.reference(SwingKind.LOW) is None
        confirmed_low = after_next_bar.reference(SwingKind.LOW)
        assert confirmed_low is not None and confirmed_low.price == 10.9


class TestMarketStructureShift:
    BEARISH_DISPLACEMENT: ClassVar[Flags] = {11: {Direction.BEARISH: True}}
    BEARISH_SWEEP: ClassVar[Flags] = {11: {Direction.BEARISH: True}}

    def test_choch_with_displacement_is_also_an_mss(self) -> None:
        breaks, _ = run(UPTREND + REVERSAL, displaced=self.BEARISH_DISPLACEMENT)

        assert [b.kind for b in breaks[-2:]] == [BreakKind.CHOCH, BreakKind.MSS]
        mss = breaks[-1]
        assert (mss.direction, mss.level, mss.time) == (Direction.BEARISH, 11.5, bar_time(11))
        assert mss.with_displacement is True

    def test_choch_without_displacement_is_not_an_mss(self) -> None:
        breaks, _ = run(UPTREND + REVERSAL)

        assert BreakKind.MSS not in [b.kind for b in breaks]
        assert breaks[-1].with_displacement is False

    def test_displacement_in_the_trend_direction_never_makes_a_bos_an_mss(self) -> None:
        breaks, _ = run(UPTREND, displaced={9: {Direction.BULLISH: True}})

        assert [b.kind for b in breaks] == [BreakKind.BOS, BreakKind.BOS]
        assert breaks[-1].with_displacement is True

    def test_mss_can_require_a_prior_liquidity_sweep(self) -> None:
        config = StructureConfig(mss_requires_sweep=True)

        without_sweep, _ = run(UPTREND + REVERSAL, config, displaced=self.BEARISH_DISPLACEMENT)
        with_sweep, _ = run(
            UPTREND + REVERSAL,
            config,
            displaced=self.BEARISH_DISPLACEMENT,
            swept=self.BEARISH_SWEEP,
        )

        assert BreakKind.MSS not in [b.kind for b in without_sweep]
        assert with_sweep[-1].kind is BreakKind.MSS
        assert with_sweep[-1].after_sweep is True

    def test_mss_is_only_reported_on_the_configured_scope(self) -> None:
        config = StructureConfig(mss_scope="internal")

        breaks, _ = run(
            UPTREND + REVERSAL, config, scope=Scope.EXTERNAL, displaced=self.BEARISH_DISPLACEMENT
        )

        assert [b.kind for b in breaks] == [BreakKind.BOS, BreakKind.BOS, BreakKind.CHOCH]


def test_downtrend_mirrors_the_uptrend_rules() -> None:
    # 把 UPTREND + REVERSAL 以 20 為軸上下翻轉：高低點互換
    mirrored = [(20 - low, 20 - high, 20 - close) for high, low, close in UPTREND + REVERSAL]

    breaks, tracker = run(mirrored)

    assert summary(breaks) == [
        (BreakKind.BOS, Direction.BEARISH, 8, bar_time(4)),
        (BreakKind.BOS, Direction.BEARISH, 6, bar_time(9)),
        (BreakKind.CHOCH, Direction.BULLISH, 8.5, bar_time(11)),
    ]
    assert tracker.trend is Direction.BULLISH
