"""回測的出場：停損、停利、跳空、同一根 K 線的先後、持有期限，以及部位管理
（分批停利、保本、移動停損）。

情境的預設值見 `tests/fixtures/backtests.py`：多單進場 100、停損 95、停利 110、20 張、沒有成本。
"""

from datetime import timedelta

import pytest

from app.core.timeframes import Timeframe
from app.core.trading import TradeDirection
from app.modules.backtesting.broker import NOTE_ENTRY_BAR_TARGET, NOTE_SAME_BAR
from app.modules.backtesting.types import ExitReason
from app.modules.labels.triple_barrier import NOTE_STOP_GAP, NOTE_TARGET_GAP
from app.modules.risk_management.contract import ContractSpec
from tests.fixtures.backtests import (
    BTC,
    FILL,
    QUIET,
    STOP_LOSS,
    TAKE_PROFIT,
    Row,
    at,
    hour_of,
    make_signal,
    make_spec,
    only_trade,
    run,
)
from tests.fixtures.bars import BAR_START

pytestmark = pytest.mark.unit

# 漲到 106（1R = 105 以上），收在 105.5
ONE_R: Row = (101.0, 106.0, 100.5, 105.5)
SHORT_FILL: Row = (98.0, 101.0, 97.0, 99.0)


# ---- 停損與停利 ----
def test_stop_loss_exits_at_the_stop_price() -> None:
    trade = only_trade(run([FILL, STOP_LOSS]))

    assert trade.exit_reason is ExitReason.STOP_LOSS
    assert trade.exit_price == 95.0
    assert trade.exit_time == at(hour_of(1))
    assert trade.gross_pnl == pytest.approx(-100.0)
    assert trade.net_pnl == pytest.approx(-100.0)
    assert trade.r_net == pytest.approx(-1.0)
    assert not trade.is_win


def test_take_profit_exits_at_the_target_price() -> None:
    trade = only_trade(run([FILL, TAKE_PROFIT]))

    assert trade.exit_reason is ExitReason.TAKE_PROFIT
    assert trade.exit_price == 110.0
    assert trade.gross_pnl == pytest.approx(200.0)
    assert trade.r_gross == pytest.approx(2.0)
    assert trade.is_win
    assert not trade.fills[-1].is_taker


def test_touching_the_stop_is_enough_to_stop_out() -> None:
    trade = only_trade(run([FILL, (101.0, 101.5, 95.0, 96.0)]))

    assert trade.exit_reason is ExitReason.STOP_LOSS


def test_touching_the_target_is_not_a_take_profit_under_the_through_rule() -> None:
    trade = only_trade(run([FILL, (101.5, 110.0, 101.0, 109.0), QUIET]))

    assert trade.exit_reason is ExitReason.END_OF_BACKTEST


def test_touching_the_target_is_a_take_profit_under_the_touch_rule() -> None:
    spec = make_spec(execution={"fill_rule": "touch"})

    trade = only_trade(run([FILL, (101.5, 110.0, 101.0, 109.0), QUIET], spec=spec))

    assert trade.exit_reason is ExitReason.TAKE_PROFIT


def test_gap_through_the_stop_exits_at_the_open() -> None:
    trade = only_trade(run([FILL, (93.0, 94.0, 92.0, 93.5)]))

    assert trade.exit_price == 93.0
    assert trade.gross_pnl == pytest.approx(-140.0)
    assert trade.r_gross == pytest.approx(-1.4)
    assert NOTE_STOP_GAP in trade.notes


def test_gap_over_the_target_still_books_the_target_price() -> None:
    trade = only_trade(run([FILL, (112.0, 113.0, 111.5, 112.5)]))

    assert trade.exit_price == 110.0
    assert NOTE_TARGET_GAP in trade.notes


def test_bar_touching_both_stop_and_target_is_a_stop_loss() -> None:
    trade = only_trade(run([FILL, (101.0, 111.0, 94.0, 100.0)]))

    assert trade.exit_reason is ExitReason.STOP_LOSS
    assert trade.exit_price == 95.0
    assert NOTE_SAME_BAR in trade.notes


def test_short_trade_takes_profit_below_and_stops_above() -> None:
    signal = make_signal(direction=TradeDirection.SHORT)

    winner = only_trade(run([SHORT_FILL, (99.0, 99.5, 89.0, 89.5)], [signal]))
    loser = only_trade(run([SHORT_FILL, (99.0, 106.0, 98.5, 105.5)], [signal]))
    gapped = only_trade(run([SHORT_FILL, (107.0, 108.0, 106.5, 107.5)], [signal]))

    assert (winner.exit_reason, winner.exit_price) == (ExitReason.TAKE_PROFIT, 90.0)
    assert winner.gross_pnl == pytest.approx(200.0)
    assert (loser.exit_reason, loser.exit_price) == (ExitReason.STOP_LOSS, 105.0)
    assert loser.gross_pnl == pytest.approx(-100.0)
    assert gapped.exit_price == 107.0
    assert gapped.gross_pnl == pytest.approx(-140.0)


# ---- 成交的那一根 ----
def test_stop_hit_on_the_entry_bar_is_a_loss() -> None:
    # 停損在進場價的另一側：價格一定先經過進場價
    trade = only_trade(run([(102.0, 103.0, 94.0, 96.0), QUIET]))

    assert trade.exit_reason is ExitReason.STOP_LOSS
    assert trade.entry_time == trade.exit_time == at(hour_of(0))
    assert trade.holding_seconds == 0


def test_target_seen_on_the_entry_bar_does_not_count_unless_the_close_is_there() -> None:
    # 最高價到過 111，但那可能發生在跌到 100 成交之前
    trade = only_trade(run([(102.0, 111.0, 99.0, 105.0), QUIET]))

    assert trade.exit_reason is ExitReason.END_OF_BACKTEST
    assert NOTE_ENTRY_BAR_TARGET in trade.notes


def test_entry_bar_closing_beyond_the_target_is_a_take_profit() -> None:
    # 收盤是最後一筆：成交之後價格一定到過停利
    trade = only_trade(run([(102.0, 112.0, 99.0, 111.0), QUIET]))

    assert trade.exit_reason is ExitReason.TAKE_PROFIT
    assert trade.exit_price == 110.0
    assert trade.entry_time == trade.exit_time
    assert NOTE_TARGET_GAP not in trade.notes


def test_entry_bar_touching_both_sides_is_a_stop_loss() -> None:
    trade = only_trade(run([(102.0, 112.0, 94.0, 111.0), QUIET]))

    assert trade.exit_reason is ExitReason.STOP_LOSS


def test_market_entry_bar_counts_its_whole_range() -> None:
    # 市價單在開盤成交，整根 K 線都是成交之後的事
    spec = make_spec(execution={"entry_order": "market"})

    trade = only_trade(run([(102.0, 111.0, 101.0, 105.0), QUIET], spec=spec))

    assert trade.exit_reason is ExitReason.TAKE_PROFIT


# ---- 持有期限與回測結束 ----
def test_position_is_closed_at_the_close_when_the_holding_limit_is_reached() -> None:
    spec = make_spec(execution={"max_holding_bars": 2})

    trade = only_trade(run([FILL, QUIET, (101.5, 102.0, 101.0, 101.2), QUIET], spec=spec))

    assert trade.exit_reason is ExitReason.TIME_LIMIT
    assert trade.exit_time == at(hour_of(2))
    assert trade.exit_price == 101.2
    assert trade.gross_pnl == pytest.approx(24.0)
    assert trade.fills[-1].is_taker
    # 回測的「勝」是淨損益 > 0；標籤把到期出場一律算成不勝，兩者的定義不同（見 BACKTESTING.md）
    assert trade.is_win


def test_stop_on_the_last_holding_bar_takes_priority_over_the_time_exit() -> None:
    spec = make_spec(execution={"max_holding_bars": 2})

    trade = only_trade(run([FILL, QUIET, STOP_LOSS, QUIET], spec=spec))

    assert trade.exit_reason is ExitReason.STOP_LOSS


def test_holding_limit_counts_bars_of_the_setup_timeframe() -> None:
    # 用 5 分鐘 K 線撮合 15 分鐘的 Setup：在 00:05–00:10 成交，那一根 15 分鐘 K 線（00:00）
    # 之後再持有 1 根 → 00:30 到期
    spec = make_spec(execution={"timeframe": "5m", "max_holding_bars": 1})

    trade = only_trade(run([QUIET, FILL, QUIET, QUIET, QUIET, QUIET, QUIET, QUIET], spec=spec))

    assert trade.entry_time == BAR_START + timedelta(minutes=10)
    assert trade.exit_reason is ExitReason.TIME_LIMIT
    assert trade.exit_time == BAR_START + timedelta(minutes=30)
    assert trade.exit_time == at(hour_of(5, timeframe=Timeframe.M5))


def test_open_position_is_closed_at_the_last_close_when_the_backtest_ends() -> None:
    result = run([FILL, QUIET])
    trade = only_trade(result)

    assert trade.exit_reason is ExitReason.END_OF_BACKTEST
    assert trade.exit_price == 101.5
    assert trade.exit_time == at(hour_of(1))
    assert trade.is_forced_exit
    assert trade.gross_pnl == pytest.approx(30.0)


# ---- 分批停利 ----
def partial_spec(r_multiple: float = 1.0, fraction: float = 0.5, **changes: object) -> object:
    targets = [{"r_multiple": r_multiple, "fraction": fraction}]
    return make_spec(management={"partial_targets": targets}, **changes)


def test_partial_target_closes_part_of_the_position() -> None:
    trade = only_trade(run([FILL, ONE_R, TAKE_PROFIT], spec=partial_spec()))

    kinds = [(fill.kind, fill.contracts, fill.price) for fill in trade.fills]
    assert kinds == [
        ("entry", 20.0, 100.0),
        ("partial_target", 10.0, 105.0),
        ("take_profit", 10.0, 110.0),
    ]
    assert trade.gross_pnl == pytest.approx(150.0)
    assert trade.exit_price == pytest.approx(107.5)
    assert trade.exit_reason is ExitReason.TAKE_PROFIT
    assert trade.r_gross == pytest.approx(1.5)


def test_stop_after_a_partial_target_only_loses_on_what_is_left() -> None:
    trade = only_trade(run([FILL, ONE_R, STOP_LOSS], spec=partial_spec()))

    assert trade.exit_reason is ExitReason.STOP_LOSS
    assert trade.gross_pnl == pytest.approx(0.0)
    assert trade.fills[-1].contracts == pytest.approx(10.0)


def test_partial_and_final_target_can_fill_in_the_same_bar() -> None:
    trade = only_trade(run([FILL, (101.0, 111.0, 100.5, 110.5)], spec=partial_spec()))

    assert [fill.kind for fill in trade.fills] == ["entry", "partial_target", "take_profit"]
    assert trade.gross_pnl == pytest.approx(150.0)


def test_partial_target_at_the_final_target_is_dropped() -> None:
    trade = only_trade(run([FILL, TAKE_PROFIT], spec=partial_spec(r_multiple=2.0)))

    assert [(fill.kind, fill.contracts) for fill in trade.fills] == [
        ("entry", 20.0),
        ("take_profit", 20.0),
    ]


def test_partial_target_smaller_than_the_minimum_order_is_skipped() -> None:
    # 資金 10 → 風險 0.1 → 0.02 張；四分之一是 0.005 張，不到最小下單數量
    spec = partial_spec(fraction=0.25, account={"initial_equity": 10})

    trade = only_trade(run([FILL, ONE_R, TAKE_PROFIT], spec=spec))

    assert trade.contracts == pytest.approx(0.02)
    assert [fill.kind for fill in trade.fills] == ["entry", "take_profit"]


def test_stop_and_partial_target_in_one_bar_is_a_full_stop() -> None:
    trade = only_trade(run([FILL, (101.0, 106.0, 94.0, 96.0)], spec=partial_spec()))

    assert [fill.kind for fill in trade.fills] == ["entry", "stop_loss"]
    assert trade.gross_pnl == pytest.approx(-100.0)
    assert NOTE_SAME_BAR in trade.notes


# ---- 保本 ----
def test_break_even_moves_the_stop_to_the_entry_price() -> None:
    spec = make_spec(management={"break_even": {"trigger_r": 1}})

    trade = only_trade(run([FILL, ONE_R, (105.0, 105.5, 99.5, 100.5)], spec=spec))

    assert trade.exit_reason is ExitReason.BREAK_EVEN_STOP
    assert trade.exit_price == 100.0
    assert trade.gross_pnl == pytest.approx(0.0)
    assert trade.stop_loss == 95.0  # 紀錄的是最初的停損


def test_break_even_only_takes_effect_from_the_next_bar() -> None:
    # 同一根先到 106 再跌到 99：新的停損這一根還沒生效；下一根開在它下面，以開盤價出場
    spec = make_spec(management={"break_even": {"trigger_r": 1}})

    trade = only_trade(
        run([FILL, (101.0, 106.0, 99.0, 99.5), (99.5, 100.2, 99.0, 99.8)], spec=spec)
    )

    assert trade.exit_reason is ExitReason.BREAK_EVEN_STOP
    assert trade.exit_time == at(hour_of(2))
    assert trade.exit_price == 99.5
    assert NOTE_STOP_GAP in trade.notes


def test_break_even_offset_locks_in_a_small_profit() -> None:
    spec = make_spec(management={"break_even": {"trigger_r": 1, "offset_r": 0.2}})

    trade = only_trade(run([FILL, ONE_R, (105.0, 105.5, 100.5, 101.5)], spec=spec))

    assert trade.exit_price == 101.0
    assert trade.gross_pnl == pytest.approx(20.0)


def test_high_of_the_entry_bar_does_not_trigger_break_even() -> None:
    # 成交那一根的最高價可能發生在成交之前：只有收盤價算數
    spec = make_spec(management={"break_even": {"trigger_r": 1}})

    trade = only_trade(run([(102.0, 106.0, 99.0, 101.0), (101.0, 101.5, 99.5, 100.2)], spec=spec))

    assert trade.exit_reason is ExitReason.END_OF_BACKTEST


# ---- 移動停損 ----
# ---- 停損是每一根收盤才移動的：那一根裡也回到新停損價的情況要數得出來 ----
def test_stop_move_whose_bar_also_traded_through_the_new_stop_is_counted() -> None:
    # 這一根到過 106（觸發保本）也回到 100 以下，收在 101：停損收盤才移到 100，部位還在
    spec = make_spec(management={"break_even": {"trigger_r": 1}})

    result = run([FILL, (101.0, 106.0, 99.5, 101.0), TAKE_PROFIT], spec=spec)

    assert only_trade(result).exit_reason is ExitReason.TAKE_PROFIT
    assert (result.stop_moves, result.stop_moves_retraced) == (1, 1)


def test_stop_move_in_a_bar_that_stayed_above_the_new_stop_is_not_flagged() -> None:
    spec = make_spec(management={"break_even": {"trigger_r": 1}})

    result = run([FILL, ONE_R, TAKE_PROFIT], spec=spec)

    assert (result.stop_moves, result.stop_moves_retraced) == (1, 0)


def test_trailing_stop_move_retraced_within_its_bar_is_counted() -> None:
    # 啟動 1R、距離 0.5R：高 108 → 新的停損 105.5；同一根的低點 104 在它下面，收 107
    spec = make_spec(management={"trailing_stop": {"activation_r": 1, "distance_r": 0.5}})

    rows = [FILL, (101.0, 108.0, 104.0, 107.0), (107.0, 111.0, 106.5, 110.5)]

    result = run(rows, spec=spec)

    assert only_trade(result).exit_reason is ExitReason.TAKE_PROFIT
    assert (result.stop_moves, result.stop_moves_retraced) == (1, 1)


def test_stop_moved_at_the_close_of_the_limit_entry_bar_is_not_ambiguous() -> None:
    # 成交的那一根只用收盤價移動停損：收盤是那一根最後的價格，之後沒有再回落的可能
    spec = make_spec(management={"trailing_stop": {"activation_r": 1, "distance_r": 0.5}})

    result = run([(102.0, 106.0, 99.0, 105.5), TAKE_PROFIT], spec=spec)

    assert (result.stop_moves, result.stop_moves_retraced) == (1, 0)


def test_strategy_without_stop_management_never_moves_a_stop() -> None:
    result = run([FILL, ONE_R, TAKE_PROFIT])

    assert (result.stop_moves, result.stop_moves_retraced) == (0, 0)


def trailing_spec(distance_r: float = 1.0) -> object:
    return make_spec(management={"trailing_stop": {"activation_r": 1, "distance_r": distance_r}})


def test_trailing_stop_follows_the_best_price() -> None:
    # 最高 108 → 停損移到 108 − 5 = 103
    rows = [FILL, (101.0, 108.0, 100.5, 107.5), (107.0, 107.5, 102.0, 102.5)]

    trade = only_trade(run(rows, spec=trailing_spec()))

    assert trade.exit_reason is ExitReason.TRAILING_STOP
    assert trade.exit_price == 103.0
    assert trade.gross_pnl == pytest.approx(60.0)


def test_trailing_stop_keeps_rising_with_new_highs() -> None:
    rows = [FILL, ONE_R, (105.5, 109.0, 104.0, 108.5), (108.0, 108.5, 103.5, 104.5)]

    trade = only_trade(run(rows, spec=trailing_spec()))

    assert trade.exit_price == 104.0


def test_trailing_stop_never_moves_back() -> None:
    # 最高 108（停損 103）之後的高點比較低：停損留在 103
    rows = [
        FILL,
        (101.0, 108.0, 104.0, 107.0),
        (107.0, 107.2, 103.5, 104.0),
        (104.0, 104.5, 102.5, 103.2),
    ]

    trade = only_trade(run(rows, spec=trailing_spec()))

    assert trade.exit_price == 103.0
    assert trade.exit_time == at(hour_of(3))


def test_trailing_stop_is_not_active_before_the_activation_level() -> None:
    rows = [FILL, (101.0, 104.0, 100.5, 103.5), (103.0, 103.5, 98.0, 98.5), QUIET]

    trade = only_trade(run(rows, spec=trailing_spec()))

    assert trade.exit_reason is ExitReason.END_OF_BACKTEST


def test_moved_stop_is_rounded_to_the_tick_size() -> None:
    # 價格最小單位 0.5：108 − 0.33 × 5 = 106.35 → 106.5
    contract = ContractSpec(BTC, 1.0, 0.5, 0.01, 0.01, 100.0)
    rows = [FILL, (101.0, 108.0, 107.0, 107.5), (107.5, 107.8, 106.0, 106.2)]

    trade = only_trade(run(rows, spec=trailing_spec(distance_r=0.33), contract=contract))

    assert trade.exit_price == 106.5


def test_break_even_and_trailing_stop_use_whichever_is_higher() -> None:
    spec = make_spec(
        management={
            "break_even": {"trigger_r": 0.5},
            "trailing_stop": {"activation_r": 1.5, "distance_r": 1},
        }
    )
    # 最高 104（0.8R）：只有保本生效 → 停損 100
    only_break_even = only_trade(
        run([FILL, (101.0, 104.0, 100.5, 103.5), (103.0, 103.5, 99.0, 99.5)], spec=spec)
    )
    # 最高 108（1.6R）：移動停損 103 比保本高
    trailing = only_trade(
        run([FILL, (101.0, 108.0, 104.0, 107.5), (107.0, 107.5, 102.0, 102.5)], spec=spec)
    )

    assert (only_break_even.exit_reason, only_break_even.exit_price) == (
        ExitReason.BREAK_EVEN_STOP,
        100.0,
    )
    assert (trailing.exit_reason, trailing.exit_price) == (ExitReason.TRAILING_STOP, 103.0)
