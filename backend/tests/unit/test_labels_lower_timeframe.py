"""Triple Barrier 標籤：同一根 K 線內「誰先發生」的判斷。

順序：①有小週期資料就用它判斷 ②否則保守假設 ③任何情況都不假設停利先到。

多單的計畫是「進場 100、停損 95（1R = 5）、停利 110（2R）」。標籤用 15 分鐘 K 線，
小週期是 5 分鐘：每根 15 分鐘 K 線底下有 3 根。
"""

from datetime import datetime, timedelta

import pytest

from app.core.timeframes import Timeframe
from app.modules.labels.triple_barrier import generate_label
from app.modules.labels.types import (
    LabelConfig,
    LabelOutcome,
    LabelResolution,
    TradeDirection,
    TradePlan,
)
from app.modules.smc.types import Bar
from tests.fixtures.bars import bar_time, close_time, make_bar, ohlc_bars

pytestmark = pytest.mark.unit

Row = tuple[float, float, float, float]
LOWER = Timeframe.M5
LOWER_PER_BAR = 3

FILL: Row = (102.0, 103.0, 99.0, 101.0)
QUIET: Row = (101.0, 102.0, 100.5, 101.5)
# 持有中的一根：最高 111（到停利）、最低 94（到停損）
BOTH: Row = (101.0, 111.0, 94.0, 100.0)
# 成交的一根同時碰到停損
ENTRY_AND_STOP: Row = (102.0, 103.0, 94.0, 96.0)
# 成交的一根同時碰到停利（沒有碰到停損）
ENTRY_AND_TARGET: Row = (104.0, 111.0, 99.0, 103.0)
# 成交的一根三個價位都碰到
ENTRY_STOP_AND_TARGET: Row = (102.0, 111.0, 94.0, 96.0)


def long_plan(**overrides: object) -> TradePlan:
    values: dict[str, object] = {
        "direction": TradeDirection.LONG,
        "entry_price": 100.0,
        "stop_loss": 95.0,
        "take_profit": 110.0,
        "reference_price": 102.0,
        "detected_at": bar_time(0),
        "max_entry_bars": 3,
        "max_holding_bars": 4,
    }
    return TradePlan(**{**values, **overrides})  # type: ignore[arg-type]


def lower_bars_of(parent_index: int, rows: list[Row]) -> list[Bar]:
    """第 `parent_index` 根 15 分鐘 K 線底下的 5 分鐘 K 線（從它的開盤起依序排列）。"""
    first = parent_index * LOWER_PER_BAR
    return [make_bar(first + offset, *row, timeframe=LOWER) for offset, row in enumerate(rows)]


def lower_close(parent_index: int, offset: int) -> datetime:
    """第 `parent_index` 根 15 分鐘 K 線底下，第 `offset` 根 5 分鐘 K 線的收盤時間。"""
    return bar_time(parent_index) + (offset + 1) * LOWER.delta


class TestBothSidesWhileHolding:
    def test_without_lower_timeframe_data_the_stop_is_assumed_first(self) -> None:
        bars = ohlc_bars([FILL, BOTH, QUIET])

        result = generate_label(long_plan(), bars)

        assert (result.outcome, result.is_win) == (LabelOutcome.SL_FIRST, False)
        assert result.resolution == LabelResolution.CONSERVATIVE_SAME_BAR
        assert (result.exit_price, result.realized_r) == (95.0, -1.0)
        assert result.exit_time == result.label_end_time == close_time(1)
        assert (result.mfe_r, result.mae_r) == (0.2, 1.0)  # 那一根的最高價不算有利幅度
        assert len(result.notes) == 1 and "沒有小週期資料" in result.notes[0]

    def test_lower_timeframe_shows_the_target_came_first(self) -> None:
        bars = ohlc_bars([FILL, BOTH])
        lower = lower_bars_of(
            1,
            [(101.0, 111.0, 100.5, 110.5), (109.0, 109.5, 94.0, 96.0), (96.0, 100.5, 95.5, 100.0)],
        )

        result = generate_label(long_plan(), bars, lower_bars=lower)

        assert (result.outcome, result.is_win) == (LabelOutcome.TP_FIRST, True)
        assert result.resolution == LabelResolution.LOWER_TIMEFRAME
        assert (result.exit_price, result.realized_r) == (110.0, 2.0)
        assert result.exit_time == lower_close(1, 0)
        assert result.label_end_time == close_time(1)  # 要等整根 15 分鐘 K 線收盤才知道結果
        assert result.seconds_to_exit == 300.0
        assert (result.bars_held, result.mfe_r, result.mae_r) == (1, 2.0, 0.2)
        assert result.notes == ()

    def test_lower_timeframe_shows_the_stop_came_first(self) -> None:
        bars = ohlc_bars([FILL, BOTH])
        lower = lower_bars_of(
            1, [(101.0, 102.0, 94.0, 96.0), (96.0, 111.0, 95.5, 110.0), (110.0, 110.5, 99.0, 100.0)]
        )

        result = generate_label(long_plan(), bars, lower_bars=lower)

        assert (result.outcome, result.is_win) == (LabelOutcome.SL_FIRST, False)
        assert result.resolution == LabelResolution.LOWER_TIMEFRAME
        assert (result.exit_price, result.realized_r) == (95.0, -1.0)
        assert (result.exit_time, result.label_end_time) == (lower_close(1, 0), close_time(1))
        assert (result.mfe_r, result.mae_r) == (0.2, 1.0)

    def test_target_in_a_later_lower_bar_counts_what_happened_before_it(self) -> None:
        bars = ohlc_bars([FILL, BOTH])
        lower = lower_bars_of(
            1,
            [
                (101.0, 104.0, 97.0, 103.0),
                (103.0, 111.0, 102.0, 110.0),
                (110.0, 110.5, 94.0, 100.0),
            ],
        )

        result = generate_label(long_plan(), bars, lower_bars=lower)

        assert result.outcome is LabelOutcome.TP_FIRST
        assert result.exit_time == lower_close(1, 1)
        assert (result.mfe_r, result.mae_r) == (2.0, 0.6)  # 出場之前最低 97

    def test_same_lower_bar_touching_both_sides_is_a_loss(self) -> None:
        bars = ohlc_bars([FILL, BOTH])
        lower = lower_bars_of(
            1,
            [(101.0, 111.0, 94.0, 100.0), (100.0, 100.5, 99.5, 100.0), (100.0, 100.2, 99.8, 100.0)],
        )

        result = generate_label(long_plan(), bars, lower_bars=lower)

        assert result.outcome is LabelOutcome.SL_FIRST
        assert result.resolution == LabelResolution.CONSERVATIVE_SAME_BAR
        assert (result.exit_time, result.label_end_time) == (lower_close(1, 0), close_time(1))
        assert len(result.notes) == 1 and "小週期" in result.notes[0]

    def test_lower_timeframe_with_a_missing_bar_is_treated_as_no_data(self) -> None:
        # 少了中間那一根：就算剩下的看起來是停利先到，也不採用
        bars = ohlc_bars([FILL, BOTH])
        complete = lower_bars_of(
            1,
            [(101.0, 111.0, 100.5, 110.5), (109.0, 109.5, 94.0, 96.0), (96.0, 100.5, 95.5, 100.0)],
        )

        result = generate_label(long_plan(), bars, lower_bars=[complete[0], complete[2]])

        assert result.outcome is LabelOutcome.SL_FIRST
        assert result.resolution == LabelResolution.CONSERVATIVE_SAME_BAR
        assert result.exit_time == close_time(1)
        assert len(result.notes) == 1 and "沒有完整涵蓋" in result.notes[0]

    @pytest.mark.parametrize("missing", [0, 2])
    def test_lower_timeframe_missing_the_first_or_last_bar_is_treated_as_no_data(
        self, missing: int
    ) -> None:
        bars = ohlc_bars([FILL, BOTH])
        complete = lower_bars_of(
            1,
            [(101.0, 111.0, 100.5, 110.5), (109.0, 109.5, 94.0, 96.0), (96.0, 111.0, 94.0, 100.0)],
        )
        partial = [bar for offset, bar in enumerate(complete) if offset != missing]

        result = generate_label(long_plan(), bars, lower_bars=partial)

        assert result.resolution == LabelResolution.CONSERVATIVE_SAME_BAR
        assert result.exit_time == close_time(1)

    def test_lower_bar_reaching_outside_the_parent_bar_is_not_used(self) -> None:
        # 一根 15 分鐘的「小週期」K 線從上一根的中間開始：不在這根 K 線的時間範圍內
        bars = ohlc_bars([FILL, BOTH])
        shifted = bar_time(1) - timedelta(minutes=5)
        straddling = Bar(shifted, shifted + timedelta(minutes=15), 101.0, 111.0, 100.5, 110.5, 1.0)
        rest = make_bar(1 * LOWER_PER_BAR + 2, 109.0, 109.5, 94.0, 100.0, timeframe=LOWER)

        result = generate_label(long_plan(), bars, lower_bars=[straddling, rest])

        assert result.outcome is LabelOutcome.SL_FIRST
        assert result.resolution == LabelResolution.CONSERVATIVE_SAME_BAR

    def test_lower_timeframe_that_contradicts_the_bar_is_treated_as_no_data(self) -> None:
        # 小週期資料完全沒有碰到停損，但 15 分鐘 K 線碰到了：不可以因此判成停利
        bars = ohlc_bars([FILL, BOTH])
        lower = lower_bars_of(
            1,
            [
                (101.0, 111.0, 100.5, 110.5),
                (110.5, 110.8, 105.0, 106.0),
                (106.0, 107.0, 99.0, 100.0),
            ],
        )

        result = generate_label(long_plan(), bars, lower_bars=lower)

        assert result.outcome is LabelOutcome.SL_FIRST
        assert result.resolution == LabelResolution.CONSERVATIVE_SAME_BAR
        assert len(result.notes) == 1 and "不一致" in result.notes[0]

    @pytest.mark.parametrize("other_parent", [None, 0])
    def test_lower_timeframe_with_nothing_inside_the_bar_is_treated_as_no_data(
        self, other_parent: int | None
    ) -> None:
        # 小週期資料是空的，或只涵蓋別的 K 線
        bars = ohlc_bars([FILL, BOTH])
        elsewhere = [] if other_parent is None else lower_bars_of(other_parent, [QUIET] * 3)

        result = generate_label(long_plan(), bars, lower_bars=elsewhere)

        assert result.outcome is LabelOutcome.SL_FIRST
        assert result.resolution == LabelResolution.CONSERVATIVE_SAME_BAR
        assert len(result.notes) == 1 and "沒有完整涵蓋" in result.notes[0]

    def test_lower_timeframe_is_not_consulted_when_one_bar_is_enough(self) -> None:
        # 只碰到停利的一根：小週期資料怎麼寫都不影響
        bars = ohlc_bars([FILL, (101.0, 111.0, 100.5, 110.5)])
        nonsense = lower_bars_of(1, [(101.0, 102.0, 50.0, 60.0)] * 3)

        result = generate_label(long_plan(), bars, lower_bars=nonsense)

        assert (result.outcome, result.resolution) == (LabelOutcome.TP_FIRST, LabelResolution.BAR)
        assert result.exit_time == close_time(1)


class TestStopOnTheEntryBar:
    def test_lower_timeframe_finds_the_fill_and_then_the_stop(self) -> None:
        bars = ohlc_bars([ENTRY_AND_STOP])
        lower = lower_bars_of(
            0, [(102.0, 103.0, 100.5, 101.0), (101.0, 101.5, 99.0, 99.5), (99.5, 100.0, 94.0, 96.0)]
        )

        result = generate_label(long_plan(), bars, lower_bars=lower)

        assert result.outcome is LabelOutcome.SL_FIRST
        assert result.resolution == LabelResolution.LOWER_TIMEFRAME
        assert (result.entry_time, result.exit_time) == (lower_close(0, 1), lower_close(0, 2))
        assert (result.bars_to_entry, result.bars_held, result.seconds_to_exit) == (1, 0, 300.0)
        assert (result.realized_r, result.mfe_r, result.mae_r) == (-1.0, 0.0, 1.0)
        assert result.label_end_time == close_time(0)

    def test_lower_bar_that_both_fills_and_stops_is_a_certain_loss(self) -> None:
        bars = ohlc_bars([ENTRY_AND_STOP])
        lower = lower_bars_of(
            0, [(102.0, 103.0, 100.5, 101.0), (101.0, 101.5, 94.0, 96.0), (96.0, 97.0, 95.5, 96.0)]
        )

        result = generate_label(long_plan(), bars, lower_bars=lower)

        assert result.outcome is LabelOutcome.SL_FIRST
        assert result.resolution == LabelResolution.LOWER_TIMEFRAME
        assert result.entry_time == result.exit_time == lower_close(0, 1)
        assert (result.seconds_to_exit, result.mfe_r, result.mae_r) == (0.0, 0.0, 1.0)
        assert result.notes == ()

    def test_lower_bar_that_fills_and_touches_both_sides_is_a_loss(self) -> None:
        # 同一根小 K 線三個價位都碰到：仍然無法分辨先後，保守視為停損
        bars = ohlc_bars([ENTRY_STOP_AND_TARGET])
        lower = lower_bars_of(
            0, [(102.0, 103.0, 100.5, 101.0), (101.0, 111.0, 94.0, 96.0), (96.0, 97.0, 95.5, 96.0)]
        )

        result = generate_label(long_plan(), bars, lower_bars=lower)

        assert result.outcome is LabelOutcome.SL_FIRST
        assert result.resolution == LabelResolution.CONSERVATIVE_SAME_BAR
        assert len(result.notes) == 1 and "停損" in result.notes[0]

    def test_target_between_the_fill_and_the_stop_is_a_win(self) -> None:
        bars = ohlc_bars([ENTRY_STOP_AND_TARGET])
        lower = lower_bars_of(
            0, [(102.0, 102.5, 99.0, 99.5), (99.5, 111.0, 99.25, 110.5), (110.5, 110.6, 94.0, 96.0)]
        )

        result = generate_label(long_plan(), bars, lower_bars=lower)

        assert (result.outcome, result.is_win) == (LabelOutcome.TP_FIRST, True)
        assert result.resolution == LabelResolution.LOWER_TIMEFRAME
        assert (result.entry_time, result.exit_time) == (lower_close(0, 0), lower_close(0, 1))
        assert (result.realized_r, result.mfe_r, result.mae_r) == (2.0, 2.0, 0.2)
        assert result.label_end_time == close_time(0)

    def test_same_bar_without_lower_timeframe_data_is_a_loss(self) -> None:
        result = generate_label(long_plan(), ohlc_bars([ENTRY_STOP_AND_TARGET]))

        assert result.outcome is LabelOutcome.SL_FIRST
        assert result.resolution == LabelResolution.CONSERVATIVE_SAME_BAR

    def test_fill_rule_also_applies_to_lower_bars(self) -> None:
        # 第 1 根小 K 線只碰到 100：預設規則下還沒成交，要到第 2 根才跌破
        bars = ohlc_bars([ENTRY_AND_STOP])
        lower = lower_bars_of(
            0, [(102.0, 103.0, 100.0, 101.0), (101.0, 101.5, 99.0, 99.5), (99.5, 100.0, 94.0, 96.0)]
        )

        through = generate_label(long_plan(), bars, lower_bars=lower)
        touch = generate_label(
            long_plan(), bars, lower_bars=lower, config=LabelConfig(fill_rule="touch")
        )

        assert (through.entry_time, touch.entry_time) == (lower_close(0, 1), lower_close(0, 0))
        assert through.outcome is touch.outcome is LabelOutcome.SL_FIRST


class TestTargetOnTheEntryBar:
    def test_target_in_a_lower_bar_after_the_fill_is_a_win(self) -> None:
        bars = ohlc_bars([ENTRY_AND_TARGET, QUIET])
        lower = lower_bars_of(
            0,
            [
                (104.0, 104.5, 99.0, 100.5),
                (100.5, 111.0, 100.25, 110.0),
                (110.0, 110.5, 102.5, 103.0),
            ],
        )

        result = generate_label(long_plan(), bars, lower_bars=lower)

        assert (result.outcome, result.is_win) == (LabelOutcome.TP_FIRST, True)
        assert result.resolution == LabelResolution.LOWER_TIMEFRAME
        assert (result.entry_time, result.exit_time) == (lower_close(0, 0), lower_close(0, 1))
        assert (result.bars_held, result.seconds_to_exit) == (0, 300.0)
        assert result.label_end_time == close_time(0)

    def test_lower_bar_that_fills_and_closes_beyond_the_target_is_a_certain_win(self) -> None:
        # 成交的那一根小 K 線收在停利之上、沒有碰到停損：成交之後一定到過停利
        bars = ohlc_bars([ENTRY_AND_TARGET, (103.0, 104.0, 94.0, 96.0)])
        lower = lower_bars_of(
            0,
            [
                (104.0, 104.5, 103.5, 104.0),
                (104.0, 111.0, 99.0, 110.5),
                (110.5, 110.75, 102.5, 103.0),
            ],
        )

        result = generate_label(long_plan(), bars, lower_bars=lower)

        assert (result.outcome, result.is_win) == (LabelOutcome.TP_FIRST, True)
        assert result.resolution == LabelResolution.LOWER_TIMEFRAME
        assert result.entry_time == result.exit_time == lower_close(0, 1)
        assert (result.realized_r, result.mfe_r, result.mae_r) == (2.0, 2.0, 0.2)
        assert result.label_end_time == close_time(0)

    def test_target_before_the_fill_does_not_count(self) -> None:
        bars = ohlc_bars([ENTRY_AND_TARGET, (103.0, 104.0, 94.0, 96.0)])
        lower = lower_bars_of(
            0,
            [
                (104.0, 111.0, 103.5, 110.0),
                (109.0, 109.5, 99.0, 100.0),
                (100.0, 103.5, 99.5, 103.0),
            ],
        )

        result = generate_label(long_plan(), bars, lower_bars=lower)

        assert result.outcome is LabelOutcome.SL_FIRST
        assert (result.resolution, result.bars_held) == (LabelResolution.BAR, 1)
        assert result.entry_time == lower_close(0, 1)
        assert result.mfe_r == 0.7  # 成交之後的小 K 線最高到 103.5
        assert any("停利" in note for note in result.notes)

    def test_lower_bar_that_both_fills_and_reaches_the_target_does_not_count(self) -> None:
        bars = ohlc_bars([ENTRY_AND_TARGET, (103.0, 104.0, 94.0, 96.0)])
        lower = lower_bars_of(
            0,
            [
                (104.0, 111.0, 99.0, 105.0),
                (105.0, 105.5, 102.0, 102.5),
                (102.5, 103.5, 102.0, 103.0),
            ],
        )

        result = generate_label(long_plan(), bars, lower_bars=lower)

        assert result.outcome is LabelOutcome.SL_FIRST
        assert (result.resolution, result.bars_held) == (LabelResolution.BAR, 1)
        assert result.entry_time == lower_close(0, 0)

    def test_entry_bar_without_stop_or_target_does_not_consult_the_lower_timeframe(self) -> None:
        # 單根就能判定成交：成交時間是那根 15 分鐘 K 線的收盤
        bars = ohlc_bars([FILL, (101.0, 111.0, 100.5, 110.5)])
        lower = lower_bars_of(
            0,
            [
                (102.0, 103.0, 99.0, 99.5),
                (99.5, 101.0, 99.25, 100.5),
                (100.5, 101.5, 100.25, 101.0),
            ],
        )

        result = generate_label(long_plan(), bars, lower_bars=lower)

        assert (result.outcome, result.entry_time) == (LabelOutcome.TP_FIRST, close_time(0))


class TestShortSide:
    """空單用同一套規則：價位全部鏡射。"""

    def short_plan(self) -> TradePlan:
        return long_plan(direction=TradeDirection.SHORT, stop_loss=105.0, take_profit=90.0)

    def test_both_sides_without_lower_timeframe_data_is_a_loss(self) -> None:
        bars = ohlc_bars([(98.0, 101.0, 97.0, 99.0), (99.0, 106.0, 89.0, 100.0)])

        result = generate_label(self.short_plan(), bars)

        assert result.outcome is LabelOutcome.SL_FIRST
        assert result.resolution == LabelResolution.CONSERVATIVE_SAME_BAR
        assert (result.exit_price, result.realized_r) == (105.0, -1.0)

    def test_lower_timeframe_shows_the_target_came_first(self) -> None:
        bars = ohlc_bars([(98.0, 101.0, 97.0, 99.0), (99.0, 106.0, 89.0, 100.0)])
        lower = lower_bars_of(
            1, [(99.0, 99.5, 89.0, 89.5), (91.0, 106.0, 90.5, 104.0), (104.0, 104.5, 99.5, 100.0)]
        )

        result = generate_label(self.short_plan(), bars, lower_bars=lower)

        assert (result.outcome, result.is_win) == (LabelOutcome.TP_FIRST, True)
        assert result.resolution == LabelResolution.LOWER_TIMEFRAME
        assert (result.exit_price, result.exit_time) == (90.0, lower_close(1, 0))
