"""Triple Barrier 標籤：成交、停利 / 停損 / 到期 / 取消，以及輸入界線的測試。

除非另外說明，多單的計畫是「進場 100、停損 95（風險 5 = 1R）、停利 110（2R）」，
空單是它的鏡射「進場 100、停損 105、停利 90」；K 線是 15 分鐘，從第 0 根起可以成交。
同一根 K 線內的先後判斷（含小週期資料）在 `test_labels_lower_timeframe.py`。
"""

import math
from datetime import timedelta

import pytest

from app.core.timeframes import Timeframe
from app.modules.labels.triple_barrier import generate_label
from app.modules.labels.types import (
    LabelConfig,
    LabelOutcome,
    LabelResolution,
    LabelResult,
    TradeDirection,
    TradePlan,
)
from tests.fixtures.bars import bar_time, close_time, make_bar, ohlc_bars

pytestmark = pytest.mark.unit

Row = tuple[float, float, float, float]

# 多單：跌破 100 成交，沒有碰到停損或停利，收在 101（+0.2R）；最低 99（-0.2R）
FILL: Row = (102.0, 103.0, 99.0, 101.0)
# 多單：只碰到進場價、沒有跌破
TOUCH: Row = (102.0, 103.0, 100.0, 101.0)
# 多單：持有中兩邊都沒有碰到
QUIET: Row = (101.0, 102.0, 100.5, 101.5)
# 空單：漲過 100 成交，收在 99（+0.2R）；最高 101（-0.2R）
SHORT_FILL: Row = (98.0, 101.0, 97.0, 99.0)


def long_plan(**overrides: object) -> TradePlan:
    values: dict[str, object] = {
        "direction": TradeDirection.LONG,
        "entry_price": 100.0,
        "stop_loss": 95.0,
        "take_profit": 110.0,
        # 成立當下的價格在進場價與停利之間：價格還要走一段才到停利
        "reference_price": 102.0,
        "detected_at": bar_time(0),
        "max_entry_bars": 3,
        "max_holding_bars": 4,
    }
    return TradePlan(**{**values, **overrides})  # type: ignore[arg-type]


def short_plan(**overrides: object) -> TradePlan:
    mirrored = {
        "direction": TradeDirection.SHORT,
        "stop_loss": 105.0,
        "take_profit": 90.0,
        "reference_price": 98.0,
    }
    return long_plan(**{**mirrored, **overrides})


def assert_nothing_was_traded(result: LabelResult) -> None:
    """沒有成交（或還不知道結果）的標籤不可以帶任何交易數值。"""
    assert result.is_win is None
    assert (result.entry_time, result.exit_time, result.exit_price) == (None, None, None)
    assert (result.realized_r, result.realized_r_net) == (None, None)
    assert (result.mfe_r, result.mae_r) == (None, None)
    assert (result.bars_to_entry, result.bars_held, result.seconds_to_exit) == (None, None, None)


class TestLongOutcomes:
    def test_target_reached_after_the_fill_is_a_win(self) -> None:
        bars = ohlc_bars([FILL, (101.0, 111.0, 100.5, 110.5)])

        result = generate_label(long_plan(), bars)

        assert result == LabelResult(
            outcome=LabelOutcome.TP_FIRST,
            is_win=True,
            entry_time=close_time(0),
            exit_time=close_time(1),
            exit_price=110.0,
            realized_r=2.0,
            realized_r_net=2.0,
            mfe_r=2.0,
            mae_r=0.2,
            bars_to_entry=1,
            bars_held=1,
            seconds_to_exit=900.0,
            label_end_time=close_time(1),
            resolution=LabelResolution.BAR,
            notes=(),
        )

    def test_stop_reached_after_the_fill_is_a_loss(self) -> None:
        bars = ohlc_bars([FILL, (101.0, 102.0, 94.0, 96.0)])

        result = generate_label(long_plan(), bars)

        assert (result.outcome, result.is_win) == (LabelOutcome.SL_FIRST, False)
        assert (result.exit_price, result.realized_r) == (95.0, -1.0)
        assert (result.mfe_r, result.mae_r) == (0.2, 1.0)
        assert (result.entry_time, result.exit_time) == (close_time(0), close_time(1))
        assert (result.bars_to_entry, result.bars_held) == (1, 1)
        assert (result.resolution, result.label_end_time) == (LabelResolution.BAR, close_time(1))

    def test_holding_to_the_time_limit_exits_at_the_last_close(self) -> None:
        bars = ohlc_bars([FILL, (101.0, 104.0, 98.0, 103.0), (103.0, 106.0, 101.0, 105.0)])

        result = generate_label(long_plan(max_holding_bars=2), bars)

        assert (result.outcome, result.is_win) == (LabelOutcome.TIME_EXPIRED, False)
        assert (result.exit_price, result.realized_r) == (105.0, 1.0)
        assert (result.mfe_r, result.mae_r) == (1.2, 0.4)
        assert (result.bars_held, result.seconds_to_exit) == (2, 1800.0)
        assert result.exit_time == result.label_end_time == close_time(2)
        assert result.resolution == LabelResolution.TIME_LIMIT

    def test_plan_is_cancelled_when_price_never_comes_back_to_the_entry(self) -> None:
        # 第 3 根才跌破進場價，但只等 2 根
        bars = ohlc_bars(
            [
                (103.0, 104.0, 101.0, 102.0),
                (102.0, 105.0, 100.5, 104.0),
                (104.0, 105.0, 99.0, 100.0),
            ]
        )

        result = generate_label(long_plan(max_entry_bars=2), bars)

        assert result.outcome is LabelOutcome.CANCELLED
        assert result.resolution == LabelResolution.NOT_FILLED
        assert result.label_end_time == close_time(1)
        assert_nothing_was_traded(result)

    def test_plan_is_cancelled_when_the_target_is_reached_before_the_entry(self) -> None:
        bars = ohlc_bars([(103.0, 104.0, 101.0, 102.0), (102.0, 110.5, 101.5, 109.0), FILL])

        result = generate_label(long_plan(), bars)

        assert result.outcome is LabelOutcome.CANCELLED
        assert result.resolution == LabelResolution.TARGET_BEFORE_ENTRY
        assert result.label_end_time == close_time(1)
        assert_nothing_was_traded(result)


class TestTargetAlreadyPassedAtDetection:
    """回撤型進場：計畫成立時價格已經越過停利（停利介於進場價與現價之間）。

    這時「價格沒有回來就先到停利」不代表行情已經走完——計畫本來就是等價格回撤到進場價，
    所以不取消，掛單一直等到成交或期限。
    """

    def test_staying_beyond_the_target_does_not_cancel_the_plan(self) -> None:
        bars = ohlc_bars(
            [
                (112.0, 113.0, 111.0, 112.0),  # 一直在停利 110 之上
                (112.0, 112.5, 104.0, 105.0),  # 回撤，還沒到進場價
                (105.0, 106.0, 99.0, 101.0),  # 跌破 100 → 成交
                (101.0, 111.0, 100.5, 110.5),  # 漲到 110 → 停利
            ]
        )

        result = generate_label(long_plan(reference_price=112.0, max_entry_bars=4), bars)

        assert (result.outcome, result.resolution) == (LabelOutcome.TP_FIRST, LabelResolution.BAR)
        assert (result.bars_to_entry, result.exit_price) == (3, 110.0)
        assert (result.entry_time, result.exit_time) == (close_time(2), close_time(3))

    def test_plan_expires_when_price_never_retraces_to_the_entry(self) -> None:
        bars = ohlc_bars(
            [
                (112.0, 113.0, 111.0, 112.0),
                (112.0, 114.0, 111.5, 113.5),
                (113.5, 115.0, 113.0, 114.0),
            ]
        )

        result = generate_label(long_plan(reference_price=112.0), bars)

        assert result.outcome is LabelOutcome.CANCELLED
        assert result.resolution == LabelResolution.NOT_FILLED
        assert result.label_end_time == close_time(2)
        assert_nothing_was_traded(result)

    def test_dipping_under_the_target_and_back_does_not_cancel_either(self) -> None:
        bars = ohlc_bars(
            [
                (112.0, 113.0, 108.0, 111.0),  # 跌到 108（還沒成交）又回到停利之上
                (111.0, 112.0, 99.0, 100.5),  # 成交；這一根的高點在成交之前，不算停利
                (100.5, 104.0, 94.0, 96.0),  # 跌破 95 → 停損
            ]
        )

        result = generate_label(long_plan(reference_price=112.0), bars)

        assert result.outcome is LabelOutcome.SL_FIRST
        assert (result.bars_to_entry, result.realized_r) == (2, -1.0)

    def test_price_exactly_at_the_target_is_already_there_only_under_the_touch_rule(self) -> None:
        # 「到停利」與成交用同一條規則：碰到就算（touch）時，成立當下剛好在停利就是已經到了
        bars = ohlc_bars([(110.0, 111.0, 109.5, 110.5), FILL, (101.0, 111.0, 100.5, 110.5)])
        plan = long_plan(reference_price=110.0)

        touch = generate_label(plan, bars, config=LabelConfig(fill_rule="touch"))
        through = generate_label(plan, bars)

        assert (touch.outcome, touch.bars_to_entry) == (LabelOutcome.TP_FIRST, 2)
        # 預設要越過才算：成立當下還沒越過停利，下一根越過了 → 價格沒有回來就先到目標
        assert through.outcome is LabelOutcome.CANCELLED
        assert through.resolution == LabelResolution.TARGET_BEFORE_ENTRY

    def test_target_just_ahead_of_price_still_cancels_when_reached_first(self) -> None:
        bars = ohlc_bars([(109.9, 110.5, 109.0, 110.2), FILL])

        result = generate_label(long_plan(reference_price=109.9), bars)

        assert result.outcome is LabelOutcome.CANCELLED
        assert result.resolution == LabelResolution.TARGET_BEFORE_ENTRY

    def test_short_plan_follows_the_same_rule(self) -> None:
        bars = ohlc_bars(
            [
                (88.0, 89.0, 87.0, 88.0),  # 一直在停利 90 之下
                (88.0, 101.0, 87.5, 99.0),  # 漲過 100 → 成交；低點在成交之前，不算停利
                (99.0, 99.5, 89.0, 89.5),  # 跌到 90 → 停利
            ]
        )

        result = generate_label(short_plan(reference_price=88.0), bars)

        assert (result.outcome, result.bars_to_entry) == (LabelOutcome.TP_FIRST, 2)
        assert result.exit_price == 90.0


class TestShortOutcomes:
    def test_target_reached_after_the_fill_is_a_win(self) -> None:
        bars = ohlc_bars([SHORT_FILL, (99.0, 99.5, 89.0, 89.5)])

        result = generate_label(short_plan(), bars)

        assert (result.outcome, result.is_win) == (LabelOutcome.TP_FIRST, True)
        assert (result.exit_price, result.realized_r) == (90.0, 2.0)
        assert (result.mfe_r, result.mae_r) == (2.0, 0.2)
        assert (result.entry_time, result.exit_time) == (close_time(0), close_time(1))
        assert result.resolution == LabelResolution.BAR

    def test_stop_reached_after_the_fill_is_a_loss(self) -> None:
        bars = ohlc_bars([SHORT_FILL, (99.0, 106.0, 98.0, 104.0)])

        result = generate_label(short_plan(), bars)

        assert (result.outcome, result.is_win) == (LabelOutcome.SL_FIRST, False)
        assert (result.exit_price, result.realized_r) == (105.0, -1.0)
        assert (result.mfe_r, result.mae_r) == (0.2, 1.0)

    def test_holding_to_the_time_limit_exits_at_the_last_close(self) -> None:
        bars = ohlc_bars([SHORT_FILL, (99.0, 102.0, 96.0, 97.0), (97.0, 99.0, 94.0, 95.0)])

        result = generate_label(short_plan(max_holding_bars=2), bars)

        assert (result.outcome, result.is_win) == (LabelOutcome.TIME_EXPIRED, False)
        assert (result.exit_price, result.realized_r) == (95.0, 1.0)
        assert (result.mfe_r, result.mae_r) == (1.2, 0.4)
        assert result.resolution == LabelResolution.TIME_LIMIT

    def test_plan_is_cancelled_when_price_never_comes_back_to_the_entry(self) -> None:
        bars = ohlc_bars([(97.0, 99.0, 96.0, 98.0), (98.0, 99.5, 95.0, 96.0)])

        result = generate_label(short_plan(max_entry_bars=2), bars)

        assert result.outcome is LabelOutcome.CANCELLED
        assert result.resolution == LabelResolution.NOT_FILLED
        assert_nothing_was_traded(result)

    def test_plan_is_cancelled_when_the_target_is_reached_before_the_entry(self) -> None:
        bars = ohlc_bars([(97.0, 99.0, 96.0, 98.0), (98.0, 98.5, 89.5, 91.0)])

        result = generate_label(short_plan(), bars)

        assert result.outcome is LabelOutcome.CANCELLED
        assert result.resolution == LabelResolution.TARGET_BEFORE_ENTRY
        assert result.label_end_time == close_time(1)

    def test_stop_gap_is_booked_at_the_worse_open(self) -> None:
        bars = ohlc_bars([SHORT_FILL, (107.0, 108.0, 106.0, 107.5)])

        result = generate_label(short_plan(), bars)

        assert (result.outcome, result.exit_price) == (LabelOutcome.SL_FIRST, 107.0)
        assert (result.realized_r, result.mae_r) == (-1.4, 1.4)


class TestInvalidPlan:
    @pytest.mark.parametrize(
        "plan",
        [
            pytest.param(long_plan(stop_loss=101.0), id="long-stop-above-entry"),
            pytest.param(long_plan(stop_loss=100.0), id="long-stop-at-entry"),
            pytest.param(long_plan(take_profit=99.0), id="long-target-below-entry"),
            pytest.param(long_plan(take_profit=100.0), id="long-target-at-entry"),
            pytest.param(short_plan(stop_loss=99.0), id="short-stop-below-entry"),
            pytest.param(short_plan(take_profit=101.0), id="short-target-above-entry"),
            pytest.param(long_plan(stop_loss=0.0), id="zero-price"),
            pytest.param(long_plan(stop_loss=-1.0), id="negative-price"),
            pytest.param(long_plan(entry_price=math.nan), id="nan-price"),
            pytest.param(long_plan(take_profit=math.inf), id="infinite-price"),
            pytest.param(long_plan(reference_price=math.nan), id="nan-reference-price"),
            pytest.param(long_plan(reference_price=0.0), id="zero-reference-price"),
            pytest.param(long_plan(max_entry_bars=0), id="no-entry-bars"),
            pytest.param(long_plan(max_holding_bars=0), id="no-holding-bars"),
            pytest.param(long_plan(direction="sideways"), id="unknown-direction"),
        ],
    )
    def test_unreasonable_plan_is_recorded_instead_of_raising(self, plan: TradePlan) -> None:
        bars = ohlc_bars([FILL, (101.0, 111.0, 100.5, 110.5)])

        result = generate_label(plan, bars)

        assert result.outcome is LabelOutcome.INVALID_SETUP
        assert result.resolution == LabelResolution.INVALID_PLAN
        assert result.label_end_time is None
        assert len(result.notes) == 1  # 說明哪裡不合理
        assert_nothing_was_traded(result)

    def test_unreasonable_plan_needs_no_bars(self) -> None:
        result = generate_label(long_plan(stop_loss=120.0), [])

        assert result.outcome is LabelOutcome.INVALID_SETUP


class TestInsufficientData:
    def test_data_ending_while_still_waiting_for_the_fill(self) -> None:
        bars = ohlc_bars([(103.0, 104.0, 101.0, 102.0), (102.0, 105.0, 100.5, 104.0)])

        result = generate_label(long_plan(max_entry_bars=3), bars)

        assert result.outcome is LabelOutcome.INCOMPLETE
        assert result.resolution == LabelResolution.INSUFFICIENT_DATA
        assert result.label_end_time is None
        assert_nothing_was_traded(result)

    def test_data_ending_while_the_position_is_still_open(self) -> None:
        bars = ohlc_bars([FILL, QUIET, QUIET])

        result = generate_label(long_plan(max_holding_bars=4), bars)

        assert result.outcome is LabelOutcome.INCOMPLETE
        assert result.resolution == LabelResolution.INSUFFICIENT_DATA
        assert result.label_end_time is None
        assert_nothing_was_traded(result)

    def test_no_bars_at_all(self) -> None:
        result = generate_label(long_plan(), [])

        assert result.outcome is LabelOutcome.INCOMPLETE

    def test_outcome_becomes_known_once_enough_bars_exist(self) -> None:
        bars = ohlc_bars([FILL, QUIET, QUIET, QUIET, QUIET])

        result = generate_label(long_plan(max_holding_bars=4), bars)

        assert result.outcome is LabelOutcome.TIME_EXPIRED
        assert (result.exit_price, result.bars_held) == (101.5, 4)


class TestFillRule:
    def test_touching_the_entry_exactly_does_not_fill_by_default(self) -> None:
        bars = ohlc_bars([TOUCH, TOUCH, TOUCH])

        result = generate_label(long_plan(max_entry_bars=3), bars)

        assert LabelConfig().fill_rule == "through"
        assert result.outcome is LabelOutcome.CANCELLED
        assert result.resolution == LabelResolution.NOT_FILLED

    def test_touching_the_entry_fills_under_the_touch_rule(self) -> None:
        bars = ohlc_bars([TOUCH, (101.0, 111.0, 100.5, 110.5)])

        result = generate_label(long_plan(), bars, config=LabelConfig(fill_rule="touch"))

        assert result.outcome is LabelOutcome.TP_FIRST
        assert (result.bars_to_entry, result.entry_time) == (1, close_time(0))
        assert result.mae_r == 0.0  # 成交那一根最低就是進場價

    def test_trading_through_the_entry_fills_under_the_default_rule(self) -> None:
        bars = ohlc_bars([TOUCH, FILL, (101.0, 111.0, 100.5, 110.5)])

        result = generate_label(long_plan(), bars)

        assert result.outcome is LabelOutcome.TP_FIRST
        assert (result.bars_to_entry, result.entry_time) == (2, close_time(1))

    @pytest.mark.parametrize(
        ("fill_rule", "expected"),
        [("through", LabelOutcome.CANCELLED), ("touch", LabelOutcome.TP_FIRST)],
    )
    def test_short_entry_follows_the_same_rule_at_the_high(
        self, fill_rule: str, expected: LabelOutcome
    ) -> None:
        touch = (98.0, 100.0, 97.0, 99.0)  # 最高剛好是進場價
        bars = ohlc_bars([touch, (99.0, 99.5, 89.0, 89.5)])
        config = LabelConfig(fill_rule=fill_rule)  # type: ignore[arg-type]

        result = generate_label(short_plan(max_entry_bars=1), bars, config=config)

        assert result.outcome is expected

    def test_bar_that_only_touches_the_entry_and_reaches_the_target_cancels_the_plan(self) -> None:
        # 預設規則下剛好碰到不算成交：這一根沒有成交卻到了停利，計畫取消
        bars = ohlc_bars([(102.0, 110.5, 100.0, 109.0), FILL])

        result = generate_label(long_plan(), bars)

        assert result.outcome is LabelOutcome.CANCELLED
        assert result.resolution == LabelResolution.TARGET_BEFORE_ENTRY

    def test_gap_through_the_entry_is_still_booked_at_the_entry_price(self) -> None:
        # 開盤 98 就在進場價之下：實際會買在 98，但不給更好的價格
        bars = ohlc_bars([(98.0, 99.0, 97.0, 98.5), (98.5, 111.0, 98.0, 110.0)])

        result = generate_label(long_plan(), bars)

        assert (result.outcome, result.realized_r) == (LabelOutcome.TP_FIRST, 2.0)
        assert (result.mfe_r, result.mae_r) == (2.0, 0.6)
        assert len(result.notes) == 1 and "跳空" in result.notes[0]


class TestTargetFillRule:
    """停利也是掛在交易所的限價單：與進場一樣依 `fill_rule` 判定，預設要越過才算成交。

    停損是觸價單，碰到就出場（不受 `fill_rule` 影響）。
    """

    AT_TARGET: Row = (101.0, 110.0, 100.5, 109.0)  # 最高剛好是停利 110
    STOPPED: Row = (109.0, 109.5, 94.0, 96.0)

    def test_high_exactly_at_the_target_is_not_a_win_under_the_default_rule(self) -> None:
        bars = ohlc_bars([FILL, self.AT_TARGET, self.STOPPED])

        result = generate_label(long_plan(), bars)

        assert (result.outcome, result.is_win) == (LabelOutcome.SL_FIRST, False)
        assert (result.bars_held, result.exit_time) == (2, close_time(2))
        assert result.mfe_r == 2.0  # 價格確實到過停利，只是掛單不保證成交

    def test_high_exactly_at_the_target_is_a_win_under_the_touch_rule(self) -> None:
        bars = ohlc_bars([FILL, self.AT_TARGET, self.STOPPED])

        result = generate_label(long_plan(), bars, config=LabelConfig(fill_rule="touch"))

        assert (result.outcome, result.exit_price) == (LabelOutcome.TP_FIRST, 110.0)
        assert (result.bars_held, result.exit_time) == (1, close_time(1))

    @pytest.mark.parametrize(
        ("fill_rule", "expected"),
        [("through", LabelOutcome.SL_FIRST), ("touch", LabelOutcome.TP_FIRST)],
    )
    def test_short_target_follows_the_same_rule_at_the_low(
        self, fill_rule: str, expected: LabelOutcome
    ) -> None:
        at_target = (99.0, 99.5, 90.0, 91.0)  # 最低剛好是停利 90
        bars = ohlc_bars([SHORT_FILL, at_target, (91.0, 106.0, 90.5, 104.0)])
        config = LabelConfig(fill_rule=fill_rule)  # type: ignore[arg-type]

        result = generate_label(short_plan(), bars, config=config)

        assert result.outcome is expected

    @pytest.mark.parametrize(
        ("fill_rule", "expected"),
        [("through", LabelOutcome.SL_FIRST), ("touch", LabelOutcome.TP_FIRST)],
    )
    def test_entry_bar_closing_exactly_at_the_target_follows_the_rule(
        self, fill_rule: str, expected: LabelOutcome
    ) -> None:
        # 成交那一根收在停利：碰到就算時是確定的停利；要越過才算時這一根不算，下一根停損
        entry_bar = (104.0, 112.0, 99.0, 110.0)
        bars = ohlc_bars([entry_bar, (110.0, 110.0, 94.0, 96.0)])
        config = LabelConfig(fill_rule=fill_rule)  # type: ignore[arg-type]

        result = generate_label(long_plan(), bars, config=config)

        assert result.outcome is expected

    @pytest.mark.parametrize(
        ("fill_rule", "expected"),
        [
            ("through", (LabelOutcome.SL_FIRST, LabelResolution.BAR)),
            ("touch", (LabelOutcome.CANCELLED, LabelResolution.TARGET_BEFORE_ENTRY)),
        ],
    )
    def test_waiting_bar_exactly_at_the_target_cancels_only_under_the_touch_rule(
        self, fill_rule: str, expected: tuple[LabelOutcome, LabelResolution]
    ) -> None:
        # 「價格沒有回來就先到目標」用同一條規則判斷有沒有到
        waiting = (103.0, 110.0, 101.0, 102.0)
        bars = ohlc_bars([waiting, (102.0, 103.0, 94.0, 96.0)])
        config = LabelConfig(fill_rule=fill_rule)  # type: ignore[arg-type]

        result = generate_label(long_plan(), bars, config=config)

        assert (result.outcome, result.resolution) == expected

    def test_stop_is_triggered_by_a_touch_whatever_the_rule(self) -> None:
        at_stop = (101.0, 102.0, 95.0, 96.0)  # 最低剛好是停損 95
        bars = ohlc_bars([FILL, at_stop])

        results = [
            generate_label(long_plan(), bars, config=LabelConfig(fill_rule=rule))  # type: ignore[arg-type]
            for rule in ("through", "touch")
        ]

        assert [result.outcome for result in results] == [LabelOutcome.SL_FIRST] * 2


class TestEntryBar:
    """成交那一根 K 線：確定的結果照實判定，先後不確定的才保守（沒有小週期資料時）。"""

    def test_stop_touched_on_the_entry_bar_is_a_certain_loss(self) -> None:
        # 停損在進場價的另一側：價格一定先經過進場價才到停損，不是假設
        bars = ohlc_bars([(102.0, 103.0, 94.0, 96.0), QUIET])

        result = generate_label(long_plan(), bars)

        assert (result.outcome, result.is_win) == (LabelOutcome.SL_FIRST, False)
        assert result.resolution == LabelResolution.BAR
        assert result.entry_time == result.exit_time == result.label_end_time == close_time(0)
        assert (result.bars_to_entry, result.bars_held, result.seconds_to_exit) == (1, 0, 0.0)
        assert (result.exit_price, result.realized_r) == (95.0, -1.0)
        assert (result.mfe_r, result.mae_r) == (0.0, 1.0)
        assert result.notes == ()

    @pytest.mark.parametrize("close", [104.0, 111.0])
    def test_entry_bar_touching_both_stop_and_target_is_a_loss(self, close: float) -> None:
        # 收在進場價之上（甚至收在停利之上）也一樣：不知道是不是停損之後才漲上去的
        bars = ohlc_bars([(102.0, 112.0, 94.0, close)])

        result = generate_label(long_plan(), bars)

        assert result.outcome is LabelOutcome.SL_FIRST
        assert result.resolution == LabelResolution.CONSERVATIVE_SAME_BAR
        assert (result.mfe_r, result.mae_r) == (0.0, 1.0)
        assert len(result.notes) == 1 and "停損" in result.notes[0]

    def test_target_touched_on_the_entry_bar_does_not_count(self) -> None:
        bars = ohlc_bars([(104.0, 111.0, 99.0, 103.0), (103.0, 104.0, 94.0, 96.0)])

        result = generate_label(long_plan(), bars)

        assert result.outcome is LabelOutcome.SL_FIRST
        assert (result.resolution, result.bars_held) == (LabelResolution.BAR, 1)
        assert result.mfe_r == 0.6  # 成交那一根只算收盤 103，不算最高 111
        assert any("停利" in note for note in result.notes)

    def test_target_must_be_reached_again_after_the_entry_bar(self) -> None:
        bars = ohlc_bars([(104.0, 111.0, 99.0, 103.0), QUIET, (101.5, 110.5, 101.0, 109.0)])

        result = generate_label(long_plan(), bars)

        assert result.outcome is LabelOutcome.TP_FIRST
        assert (result.bars_held, result.exit_time) == (2, close_time(2))

    @pytest.mark.parametrize("close", [110.5, 111.0])
    def test_entry_bar_closing_beyond_the_target_is_a_certain_win(self, close: float) -> None:
        # 收盤是這一根的最後一筆：成交之後價格一定到過停利，而且這一根沒有碰到停損
        bars = ohlc_bars([(104.0, 112.0, 99.0, close), (103.0, 104.0, 94.0, 96.0)])

        result = generate_label(long_plan(), bars)

        assert (result.outcome, result.is_win) == (LabelOutcome.TP_FIRST, True)
        assert result.resolution == LabelResolution.BAR
        assert result.entry_time == result.exit_time == result.label_end_time == close_time(0)
        assert (result.bars_to_entry, result.bars_held, result.seconds_to_exit) == (1, 0, 0.0)
        assert (result.exit_price, result.realized_r) == (110.0, 2.0)
        assert (result.mfe_r, result.mae_r) == (2.0, 0.2)
        assert result.notes == ()

    def test_entry_bar_opening_beyond_the_target_is_not_reported_as_a_gap(self) -> None:
        # 開盤時還沒有部位：開在停利之上不是「跳空越過停利」
        bars = ohlc_bars([(111.0, 112.0, 99.0, 110.5)])

        result = generate_label(long_plan(), bars)

        assert result.outcome is LabelOutcome.TP_FIRST
        assert result.notes == ()


class TestGaps:
    def test_gap_through_the_stop_exits_at_the_open(self) -> None:
        bars = ohlc_bars([FILL, (93.0, 94.0, 92.0, 93.5)])

        result = generate_label(long_plan(), bars)

        assert (result.outcome, result.exit_price) == (LabelOutcome.SL_FIRST, 93.0)
        assert (result.realized_r, result.mae_r) == (-1.4, 1.4)
        assert len(result.notes) == 1 and "跳空" in result.notes[0]

    def test_open_exactly_at_the_stop_is_not_a_gap(self) -> None:
        bars = ohlc_bars([FILL, (95.0, 96.0, 94.0, 95.5)])

        result = generate_label(long_plan(), bars)

        assert (result.exit_price, result.realized_r, result.notes) == (95.0, -1.0, ())

    def test_gap_through_the_target_gets_no_better_price(self) -> None:
        bars = ohlc_bars([FILL, (112.0, 113.0, 111.0, 112.5)])

        result = generate_label(long_plan(), bars)

        assert (result.outcome, result.exit_price) == (LabelOutcome.TP_FIRST, 110.0)
        assert (result.realized_r, result.mfe_r) == (2.0, 2.0)
        assert len(result.notes) == 1 and "跳空" in result.notes[0]

    def test_gap_through_both_the_entry_and_the_stop_gets_the_worst_of_both(self) -> None:
        # 開盤 93：進場不給更好的價格（記 100），停損卻用更差的開盤價（記 93）
        bars = ohlc_bars([(93.0, 94.0, 92.0, 93.5)])

        result = generate_label(long_plan(), bars)

        assert result.outcome is LabelOutcome.SL_FIRST
        assert result.resolution == LabelResolution.BAR
        assert (result.exit_price, result.realized_r, result.mae_r) == (93.0, -1.4, 1.4)
        assert len(result.notes) == 2 and all("跳空" in note for note in result.notes)


class TestExcursions:
    def test_entry_bar_counts_its_close_but_not_its_high_as_favourable(self) -> None:
        bars = ohlc_bars([(102.0, 109.0, 99.0, 101.0), QUIET])

        result = generate_label(long_plan(max_holding_bars=1), bars)

        assert result.outcome is LabelOutcome.TIME_EXPIRED
        assert (result.mfe_r, result.mae_r) == (0.4, 0.2)  # 後一根最高 102；成交那根最低 99

    def test_excursions_are_never_negative(self) -> None:
        bars = ohlc_bars([(102.0, 103.0, 99.0, 99.5), (99.5, 99.8, 98.0, 98.5)])

        result = generate_label(long_plan(max_holding_bars=1), bars)

        assert result.realized_r == pytest.approx(-0.3)
        assert (result.mfe_r, result.mae_r) == (0.0, 0.4)

    def test_high_of_the_stop_bar_is_not_favourable(self) -> None:
        bars = ohlc_bars([FILL, (101.0, 109.0, 94.0, 96.0)])

        result = generate_label(long_plan(), bars)

        assert (result.outcome, result.mfe_r) == (LabelOutcome.SL_FIRST, 0.2)

    def test_favourable_excursion_stops_at_the_target(self) -> None:
        bars = ohlc_bars([FILL, (101.0, 115.0, 100.5, 114.0)])

        result = generate_label(long_plan(), bars)

        assert (result.outcome, result.mfe_r) == (LabelOutcome.TP_FIRST, 2.0)

    def test_low_of_the_target_bar_counts_as_adverse(self) -> None:
        bars = ohlc_bars([FILL, (101.0, 111.0, 97.0, 110.0)])

        result = generate_label(long_plan(), bars)

        assert (result.outcome, result.mae_r) == (LabelOutcome.TP_FIRST, 0.6)


class TestCosts:
    COSTLY = LabelConfig(cost_per_side_pct=0.05)

    def test_costs_of_both_sides_are_deducted_in_r(self) -> None:
        bars = ohlc_bars([FILL, (101.0, 111.0, 100.5, 110.5)])

        result = generate_label(long_plan(), bars, config=self.COSTLY)

        # (100 + 110) × 0.05% ÷ 風險 5 = 0.021R
        assert result.realized_r == 2.0
        assert result.realized_r_net == pytest.approx(1.979)

    def test_costs_make_a_loss_larger(self) -> None:
        bars = ohlc_bars([FILL, (101.0, 102.0, 94.0, 96.0)])

        result = generate_label(long_plan(), bars, config=self.COSTLY)

        assert result.realized_r_net == pytest.approx(-1.0195)

    def test_short_costs_use_the_actual_prices(self) -> None:
        bars = ohlc_bars([SHORT_FILL, (99.0, 99.5, 89.0, 89.5)])

        result = generate_label(short_plan(), bars, config=self.COSTLY)

        assert result.realized_r_net == pytest.approx(2.0 - 0.019)

    def test_costs_do_not_change_the_outcome(self) -> None:
        bars = ohlc_bars([FILL, (101.0, 111.0, 100.5, 110.5)])

        result = generate_label(long_plan(), bars, config=LabelConfig(cost_per_side_pct=50.0))

        assert (result.outcome, result.is_win) == (LabelOutcome.TP_FIRST, True)
        assert result.realized_r_net == pytest.approx(2.0 - 21.0)


class TestDetectionBoundary:
    FUTURE = (FILL, QUIET, (101.5, 111.0, 101.0, 110.0))

    def test_bars_before_the_detection_time_cannot_change_the_result(self) -> None:
        plan = long_plan(detected_at=bar_time(3))
        calm = [QUIET, QUIET, QUIET]
        wild = [(100.0, 500.0, 1.0, 50.0), (50.0, 111.0, 94.0, 99.0), (99.0, 99.5, 90.0, 91.0)]

        after_calm = generate_label(plan, ohlc_bars([*calm, *self.FUTURE]))
        after_wild = generate_label(plan, ohlc_bars([*wild, *self.FUTURE]))
        alone = generate_label(plan, ohlc_bars([*calm, *self.FUTURE])[3:])

        assert after_calm == after_wild == alone
        assert after_calm.outcome is LabelOutcome.TP_FIRST
        assert (after_calm.bars_to_entry, after_calm.entry_time) == (1, close_time(3))

    def test_bar_already_open_at_the_detection_time_is_ignored(self) -> None:
        # 計畫在第 1 根進行到一半時成立：那一根的開盤早於成立時刻，不可以用來成交
        plan = long_plan(detected_at=bar_time(1) + timedelta(minutes=1))
        bars = ohlc_bars([QUIET, (102.0, 103.0, 94.0, 96.0), FILL, (101.0, 111.0, 100.5, 110.5)])

        result = generate_label(plan, bars)

        assert result.outcome is LabelOutcome.TP_FIRST
        assert (result.bars_to_entry, result.entry_time) == (1, close_time(2))
        # 第 1 根剩下的 14 分鐘沒有被看到：如實註明
        assert len(result.notes) == 1 and "成立之後" in result.notes[0]

    def test_only_bars_before_the_detection_time_means_no_data_yet(self) -> None:
        result = generate_label(long_plan(detected_at=bar_time(5)), ohlc_bars([FILL, QUIET]))

        assert result.outcome is LabelOutcome.INCOMPLETE


class TestInputValidation:
    def test_bars_out_of_order_are_rejected(self) -> None:
        bars = ohlc_bars([FILL, QUIET, QUIET])

        with pytest.raises(ValueError, match="依時間遞增"):
            generate_label(long_plan(), [bars[1], bars[0], bars[2]])

    def test_duplicated_bars_are_rejected(self) -> None:
        bars = ohlc_bars([FILL, QUIET])

        with pytest.raises(ValueError, match="依時間遞增"):
            generate_label(long_plan(), [bars[0], bars[0], bars[1]])

    def test_overlapping_bars_are_rejected(self) -> None:
        hourly = make_bar(0, *FILL, timeframe=Timeframe.H1)
        inside = make_bar(1, *QUIET)

        with pytest.raises(ValueError, match="不可重疊"):
            generate_label(long_plan(), [hourly, inside])

    def test_disorder_before_the_detection_time_is_rejected_too(self) -> None:
        bars = ohlc_bars([QUIET, QUIET, FILL, QUIET])

        with pytest.raises(ValueError, match="依時間遞增"):
            generate_label(long_plan(detected_at=bar_time(2)), [bars[1], bars[0], *bars[2:]])

    def test_lower_timeframe_bars_out_of_order_are_rejected(self) -> None:
        lower = [make_bar(index, *QUIET, timeframe=Timeframe.M5) for index in (1, 0)]

        with pytest.raises(ValueError, match="lower_bars"):
            generate_label(long_plan(), ohlc_bars([FILL]), lower_bars=lower)

    def test_detection_time_without_a_timezone_is_rejected(self) -> None:
        naive = bar_time(0).replace(tzinfo=None)

        with pytest.raises(ValueError, match="時區"):
            generate_label(long_plan(detected_at=naive), ohlc_bars([FILL]))


class TestMissingBars:
    def test_gap_inside_the_label_window_is_noted(self) -> None:
        # 第 1 根缺漏：照樣以現有的 K 線計數，但註明缺漏期間沒有納入判斷
        bars = [make_bar(0, *FILL), make_bar(2, 101.0, 111.0, 100.5, 110.5)]

        result = generate_label(long_plan(), bars)

        assert (result.outcome, result.bars_held) == (LabelOutcome.TP_FIRST, 1)
        assert result.exit_time == close_time(2)
        assert len(result.notes) == 1 and "缺漏" in result.notes[0]

    def test_gap_right_after_the_detection_is_noted(self) -> None:
        # 成立之後的頭兩根缺漏：第一根可用的 K 線比成立時刻晚開盤，中間的價格沒有看到
        bars = [make_bar(2, *FILL), make_bar(3, 101.0, 111.0, 100.5, 110.5)]

        result = generate_label(long_plan(), bars)

        assert (result.outcome, result.bars_to_entry) == (LabelOutcome.TP_FIRST, 1)
        assert len(result.notes) == 1 and "成立之後" in result.notes[0]

    def test_gap_right_after_the_detection_is_noted_on_a_cancelled_plan(self) -> None:
        bars = [make_bar(2, *QUIET), make_bar(3, *QUIET), make_bar(4, *QUIET)]

        result = generate_label(long_plan(), bars)

        assert result.outcome is LabelOutcome.CANCELLED
        assert any("成立之後" in note for note in result.notes)

    def test_gap_after_the_outcome_is_not_noted(self) -> None:
        bars = [make_bar(0, *FILL), make_bar(1, 101.0, 111.0, 100.5, 110.5), make_bar(5, *QUIET)]

        result = generate_label(long_plan(), bars)

        assert result.notes == ()


class TestConfigAndResult:
    @pytest.mark.parametrize("cost", [-0.01, math.nan, math.inf])
    def test_cost_must_be_a_finite_non_negative_number(self, cost: float) -> None:
        with pytest.raises(ValueError, match="cost_per_side_pct"):
            LabelConfig(cost_per_side_pct=cost)

    def test_unknown_fill_rule_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="fill_rule"):
            LabelConfig(fill_rule="market")  # type: ignore[arg-type]

    def test_time_to_target_is_only_set_for_a_win(self) -> None:
        win = generate_label(long_plan(), ohlc_bars([FILL, (101.0, 111.0, 100.5, 110.5)]))

        assert (win.time_to_tp, win.time_to_sl) == (900.0, None)

    def test_time_to_stop_is_only_set_for_a_loss(self) -> None:
        loss = generate_label(long_plan(), ohlc_bars([FILL, QUIET, (101.5, 102.0, 94.0, 96.0)]))

        assert (loss.time_to_tp, loss.time_to_sl) == (None, 1800.0)

    def test_neither_time_is_set_when_the_position_expires(self) -> None:
        expired = generate_label(long_plan(max_holding_bars=1), ohlc_bars([FILL, QUIET]))

        assert expired.outcome is LabelOutcome.TIME_EXPIRED
        assert (expired.time_to_tp, expired.time_to_sl) == (None, None)

    def test_result_is_immutable(self) -> None:
        result = generate_label(long_plan(), ohlc_bars([FILL, QUIET]))

        with pytest.raises(AttributeError):
            result.outcome = LabelOutcome.TP_FIRST  # type: ignore[misc]
