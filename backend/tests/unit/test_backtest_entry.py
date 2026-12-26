"""回測的進場：限價、市價、觸價三種進場單什麼時候成交、成交在哪個價格、什麼時候取消。

情境的預設值見 `tests/fixtures/backtests.py`。
"""

from datetime import timedelta

import pytest

from app.core.trading import TradeDirection
from app.modules.backtesting.broker import NOTE_RESIZED
from app.modules.backtesting.config import BacktestSpec
from app.modules.backtesting.types import ExitReason, Invalidation, OrderOutcome
from app.modules.risk_management.contract import ContractSpec
from tests.fixtures.backtests import (
    BTC,
    FILL,
    QUIET,
    Row,
    at,
    hour_of,
    make_signal,
    make_spec,
    only_trade,
    run,
)

pytestmark = pytest.mark.unit

# 只碰到進場價、沒有跌破
TOUCH: Row = (102.0, 103.0, 100.0, 101.0)
# 還沒到進場價就先漲過停利
RUN_AWAY: Row = (102.0, 111.0, 101.0, 110.5)
# 空單：漲過 100 成交，收在 99
SHORT_FILL: Row = (98.0, 101.0, 97.0, 99.0)


# ---- 限價進場 ----
def test_limit_order_fills_at_the_limit_price_once_price_trades_through_it() -> None:
    trade = only_trade(run([QUIET, FILL, QUIET]))

    assert trade.entry_price == 100.0
    assert trade.entry_time == at(hour_of(1))
    assert trade.fills[0].kind == "entry"
    assert not trade.fills[0].is_taker


def test_position_size_follows_the_risk_budget() -> None:
    # 權益 10,000 × 1% = 100；每張到停損虧 5 → 20 張，名目 2,000
    trade = only_trade(run([FILL, QUIET]))

    assert trade.contracts == pytest.approx(20.0)
    assert trade.notional == pytest.approx(2_000.0)
    assert trade.initial_risk == pytest.approx(100.0)


def test_touching_the_limit_is_not_a_fill_under_the_through_rule() -> None:
    result = run([TOUCH, QUIET])

    assert result.trades == ()
    assert result.orders == {OrderOutcome.END_OF_BACKTEST.value: 1}


def test_touching_the_limit_is_a_fill_under_the_touch_rule() -> None:
    result = run([TOUCH, QUIET], spec=make_spec(execution={"fill_rule": "touch"}))

    assert only_trade(result).entry_time == at(hour_of(0))


def test_short_limit_order_fills_when_price_trades_above_it() -> None:
    trade = only_trade(
        run([SHORT_FILL, (99.0, 99.5, 98.0, 98.5)], [make_signal(direction=TradeDirection.SHORT)])
    )

    assert trade.direction is TradeDirection.SHORT
    assert trade.entry_price == 100.0


def test_order_cannot_fill_on_a_bar_that_opened_before_it_existed() -> None:
    # Setup 在第 0 根收盤時成立；第 0 根自己跌破了進場價，但那是下單之前的事
    signal = make_signal(hour_of(0))

    result = run([FILL, QUIET, QUIET], [signal])

    assert result.trades == ()


def test_order_fills_on_the_first_bar_that_opens_after_it_was_created() -> None:
    signal = make_signal(hour_of(0))

    trade = only_trade(run([QUIET, FILL, QUIET], [signal]))

    assert trade.entry_time == at(hour_of(1))


def test_gap_through_the_limit_still_books_the_limit_price() -> None:
    # 開盤就在進場價之下：不給更好的價格
    trade = only_trade(run([(99.0, 101.5, 98.5, 101.0), QUIET]))

    assert trade.entry_price == 100.0
    assert any("跳空越過進場價" in note for note in trade.notes)


def test_unfilled_order_expires_at_the_setup_deadline() -> None:
    # 5 小時後到期 = 20 根 15 分鐘 K 線；第 21 根才跌破
    result = run([QUIET] * 20 + [FILL, QUIET])

    assert result.trades == ()
    assert result.orders == {OrderOutcome.EXPIRED.value: 1}


def test_order_can_still_fill_on_the_last_bar_before_the_deadline() -> None:
    trade = only_trade(run([QUIET] * 19 + [FILL, QUIET]))

    assert trade.entry_time == at(hour_of(19))


def test_order_is_cancelled_when_price_reaches_the_target_before_filling() -> None:
    result = run([RUN_AWAY, FILL, QUIET])

    assert result.trades == ()
    assert result.orders == {OrderOutcome.TARGET_BEFORE_ENTRY.value: 1}


def test_target_already_behind_the_price_does_not_cancel_the_order() -> None:
    # 成立當下的價格已經在停利之上（回撤型進場）：停在停利的另一邊是常態
    signal = make_signal(reference_price=112.0)

    trade = only_trade(
        run([(112.0, 113.0, 111.0, 112.0), (111.0, 111.5, 99.0, 101.0), QUIET], [signal])
    )

    assert trade.entry_time == at(hour_of(1))


def test_invalidation_cancels_an_order_that_has_not_filled() -> None:
    signal = make_signal()
    invalidation = Invalidation(signal.setup.setup_id, signal.setup.symbol, at(hour_of(0)), "bos")

    result = run([QUIET, FILL, QUIET], [signal], invalidations=[invalidation])

    assert result.trades == ()
    assert result.orders == {OrderOutcome.INVALIDATED.value: 1}


def test_order_filled_in_the_bar_that_ends_at_the_invalidation_stays_filled() -> None:
    # 失效是在第 0 根收盤時才知道的；那一根裡已經成交
    signal = make_signal()
    invalidation = Invalidation(signal.setup.setup_id, signal.setup.symbol, at(hour_of(0)), "bos")

    trade = only_trade(run([FILL, QUIET], [signal], invalidations=[invalidation]))

    assert trade.entry_time == at(hour_of(0))


def test_invalidation_after_the_fill_does_not_close_the_position() -> None:
    signal = make_signal()
    invalidation = Invalidation(signal.setup.setup_id, signal.setup.symbol, at(hour_of(1)), "bos")

    trade = only_trade(run([FILL, QUIET, QUIET], [signal], invalidations=[invalidation]))

    assert trade.exit_reason is ExitReason.END_OF_BACKTEST


# ---- 市價進場 ----
def test_market_order_fills_at_the_open_of_the_next_bar() -> None:
    spec = make_spec(execution={"entry_order": "market"})

    trade = only_trade(run([(101.0, 102.0, 100.5, 101.5), QUIET], spec=spec))

    assert trade.entry_price == 101.0
    assert trade.entry_time == at(hour_of(0))
    assert trade.fills[0].is_taker


def test_market_order_is_sized_from_the_price_at_the_decision() -> None:
    # 成立當下的價格 102：到停損 95 的距離是 7 → 100 ÷ 7 = 14.28 張
    spec = make_spec(execution={"entry_order": "market"})

    trade = only_trade(run([(102.0, 103.0, 101.0, 102.0), QUIET], spec=spec))

    assert trade.contracts == pytest.approx(14.28)


@pytest.mark.parametrize(("first_open", "contracts"), [(104.0, 11.10), (108.0, 7.68)])
def test_market_order_filled_further_from_the_stop_is_cut_to_the_risk_budget(
    first_open: float, contracts: float
) -> None:
    # 預算是權益的 1% = 100。開盤比決策時的 102 高：每張到停損的距離變大，張數要跟著減少
    spec = make_spec(execution={"entry_order": "market"})

    trade = only_trade(run([(first_open, first_open + 0.5, 94.0, 94.5)], spec=spec))

    assert trade.contracts == pytest.approx(contracts)
    assert trade.exit_reason is ExitReason.STOP_LOSS
    assert -100.0 <= trade.net_pnl < -99.0
    assert NOTE_RESIZED in trade.notes


def test_market_order_filled_closer_to_the_stop_keeps_its_size() -> None:
    # 開盤比決策時低：風險變小，但張數不會因此放大
    spec = make_spec(execution={"entry_order": "market"})

    result = run([(100.0, 101.0, 99.5, 100.5), QUIET], spec=spec)

    trade = only_trade(result)
    assert trade.contracts == pytest.approx(14.28)
    assert NOTE_RESIZED not in trade.notes
    assert result.orders == {OrderOutcome.FILLED.value: 1}


def test_market_order_is_dropped_when_the_budget_no_longer_buys_the_minimum_size() -> None:
    # 最少要下 10 張：決策時 14.28 張 → 14 張；開盤 108 之後只剩 7 張，不到最小下單數量
    coarse = ContractSpec(BTC, 1.0, 0.01, 1.0, 10.0, 100.0)
    spec = make_spec(execution={"entry_order": "market"})

    result = run([(108.0, 108.5, 94.0, 94.5)], spec=spec, contract=coarse)

    assert result.trades == ()
    assert result.orders == {OrderOutcome.PRICE_MOVED.value: 1}


def test_market_order_is_dropped_when_the_open_is_already_beyond_the_stop() -> None:
    spec = make_spec(execution={"entry_order": "market"})

    result = run([(94.0, 96.0, 93.0, 95.5), QUIET], spec=spec)

    assert result.trades == ()
    assert result.orders == {OrderOutcome.PRICE_MOVED.value: 1}


# ---- 觸價進場 ----
def stop_entry_spec(min_risk_reward: float = 0.5) -> BacktestSpec:
    # 觸發價 = 成立當下的價格 102 + 0.4 × 5 = 104 → 風險 9、報酬 6，盈虧比 0.67
    return make_spec(
        execution={"entry_order": "stop", "stop_entry_offset_r": 0.4},
        decision={"min_risk_reward": min_risk_reward},
    )


def test_stop_entry_that_leaves_too_little_reward_is_rejected() -> None:
    # 追價進場把盈虧比從 2 壓到 0.67：低於下限 1.0 就不下單
    result = run([(102.0, 104.5, 102.0, 104.2), QUIET], spec=stop_entry_spec(min_risk_reward=1.0))

    assert result.trades == ()
    assert result.decisions == {"reject:risk_reward": 1}
    assert result.orders == {}


def test_stop_order_waits_until_price_reaches_the_trigger() -> None:
    trade = only_trade(
        run(
            [(102.0, 103.5, 101.0, 103.0), (103.0, 104.5, 102.5, 104.2), QUIET],
            spec=stop_entry_spec(),
        )
    )

    assert trade.entry_price == 104.0
    assert trade.entry_time == at(hour_of(1))
    assert trade.fills[0].is_taker


def test_stop_order_gapped_over_fills_at_the_open() -> None:
    trade = only_trade(run([(105.0, 106.0, 104.5, 105.5), QUIET], spec=stop_entry_spec()))

    assert trade.entry_price == 105.0


def test_stop_order_gapped_far_over_the_trigger_is_cut_to_the_risk_budget() -> None:
    # 觸發價 104（到停損 9）→ 100 ÷ 9 = 11.11 張；
    # 跳空開在 109（到停損 14）→ 11.11 × 9 ÷ 14 = 7.14 張
    spec = make_spec(
        execution={"entry_order": "stop", "stop_entry_offset_r": 0.4},
        decision={"min_risk_reward": 0.05},
    )

    trade = only_trade(run([(109.0, 109.5, 108.0, 109.0), (109.0, 109.2, 94.0, 94.5)], spec=spec))

    assert trade.entry_price == 109.0
    assert trade.contracts == pytest.approx(7.14)
    assert -100.0 <= trade.net_pnl < -99.0


def test_stop_order_filled_at_its_trigger_keeps_its_size() -> None:
    trade = only_trade(
        run([(102.0, 104.5, 102.0, 104.2), QUIET], spec=stop_entry_spec()),
    )

    assert trade.contracts == pytest.approx(11.11)
    assert NOTE_RESIZED not in trade.notes


def test_stop_order_is_cancelled_when_price_hits_the_stop_loss_first() -> None:
    result = run([(102.0, 103.0, 94.0, 96.0), (96.0, 105.0, 95.5, 104.5)], spec=stop_entry_spec())

    assert result.trades == ()
    assert result.orders == {OrderOutcome.STOP_BEFORE_ENTRY.value: 1}


def test_stop_order_triggered_and_stopped_in_one_bar_is_a_loss() -> None:
    # 同一根先後不明：保守地當成觸發之後才到停損
    trade = only_trade(run([(102.0, 104.5, 94.0, 96.0), QUIET], spec=stop_entry_spec()))

    assert trade.exit_reason is ExitReason.STOP_LOSS
    assert trade.entry_price == 104.0
    assert trade.exit_price == 95.0


# ---- 一張單只成交一次 ----
def test_filled_order_is_counted_once() -> None:
    result = run([FILL, QUIET, FILL, QUIET])

    assert result.orders == {OrderOutcome.FILLED.value: 1}
    assert len(result.trades) == 1


def test_setup_outside_the_backtest_range_is_ignored() -> None:
    late = make_signal(48.0)

    result = run([FILL, QUIET], [late])

    assert result.signals == 0
    assert result.trades == ()


def test_deadline_is_aligned_to_the_setup_timeframe() -> None:
    # 到期時間不在 15 分鐘的格線上：跨過期限的那一根不算
    signal = make_signal(expires_at=at(0.0) + timedelta(minutes=40))

    result = run([QUIET, QUIET, FILL, QUIET], [signal])

    assert result.orders == {OrderOutcome.EXPIRED.value: 1}
