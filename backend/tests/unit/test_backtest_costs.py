"""回測的交易成本：手續費（每次成交只收一次）、滑價、點差、資金費率，
以及「餘額的變化 = 每一筆淨損益的總和」。

情境的預設值見 `tests/fixtures/backtests.py`：多單進場 100、停損 95、停利 110。
"""

import pytest

from app.core.trading import TradeDirection
from app.modules.backtesting.types import ExitReason
from tests.fixtures.backtests import (
    FILL,
    QUIET,
    STOP_LOSS,
    TAKE_PROFIT,
    Row,
    at,
    make_signal,
    make_spec,
    only_trade,
    run,
)

pytestmark = pytest.mark.unit

MAKER, TAKER = 0.02, 0.05
FEES = {"maker_fee_pct": MAKER, "taker_fee_pct": TAKER}
# 滑價 0.1%、點差 0.02%：吃單成交的價格差 0.1% + 0.01% = 0.11%
SLIPPAGE = {"slippage_pct": 0.1, "spread_pct": 0.02}
TAKER_SLIP = 0.0011
ONE_R: Row = (101.0, 106.0, 100.5, 105.5)
SHORT_FILL: Row = (98.0, 101.0, 97.0, 99.0)
RATE = 0.0001


# ---- 手續費 ----
def test_limit_entry_and_take_profit_pay_the_maker_fee_once_each() -> None:
    trade = only_trade(run([FILL, TAKE_PROFIT], spec=make_spec(execution=FEES)))

    entry_fee = trade.contracts * 100.0 * MAKER / 100
    exit_fee = trade.contracts * 110.0 * MAKER / 100
    assert [fill.fee for fill in trade.fills] == pytest.approx([entry_fee, exit_fee])
    assert trade.fees == pytest.approx(entry_fee + exit_fee)
    assert trade.net_pnl == pytest.approx(trade.gross_pnl - entry_fee - exit_fee)


def test_stop_loss_pays_the_taker_fee() -> None:
    trade = only_trade(run([FILL, STOP_LOSS], spec=make_spec(execution=FEES)))

    assert trade.fills[-1].is_taker
    assert trade.fills[-1].fee == pytest.approx(trade.contracts * 95.0 * TAKER / 100)


def test_position_is_sized_so_that_the_loss_with_costs_stays_within_the_budget() -> None:
    # 每單位到停損虧 5，加上預估的成本 100 × 0.02% + 95 × 0.05% = 0.0675 → 100 ÷ 5.0675 = 19.73 張
    trade = only_trade(run([FILL, STOP_LOSS], spec=make_spec(execution=FEES)))

    assert trade.contracts == pytest.approx(19.73)
    assert -100.0 <= trade.net_pnl < -99.9
    assert trade.r_net < trade.r_gross == pytest.approx(-1.0)


def test_market_entry_pays_the_taker_fee() -> None:
    spec = make_spec(execution={"entry_order": "market", **FEES})

    trade = only_trade(run([(102.0, 103.0, 101.0, 102.0), QUIET], spec=spec))

    assert trade.fills[0].is_taker
    assert trade.fills[0].fee == pytest.approx(trade.contracts * 102.0 * TAKER / 100)


def test_limit_order_that_is_marketable_when_placed_pays_the_taker_fee() -> None:
    # 成立當下的價格（99）已經在掛單價（100）之下：這張買單一掛出去就會吃到賣單
    signal = make_signal(reference_price=99.0)

    trade = only_trade(
        run([(99.0, 101.0, 98.5, 100.5), QUIET], [signal], spec=make_spec(execution=FEES))
    )

    assert trade.entry_price == 100.0
    assert trade.fills[0].is_taker
    assert trade.fills[0].fee == pytest.approx(trade.contracts * 100.0 * TAKER / 100)


def test_every_fill_of_a_scaled_out_trade_is_charged_once() -> None:
    spec = make_spec(
        execution=FEES, management={"partial_targets": [{"r_multiple": 1, "fraction": 0.5}]}
    )

    trade = only_trade(run([FILL, ONE_R, STOP_LOSS], spec=spec))

    rates = [MAKER, MAKER, TAKER]
    paired = zip(trade.fills, rates, strict=True)
    expected = [fill.contracts * fill.price * rate / 100 for fill, rate in paired]
    assert [fill.kind for fill in trade.fills] == ["entry", "partial_target", "stop_loss"]
    assert [fill.fee for fill in trade.fills] == pytest.approx(expected)
    assert trade.fees == pytest.approx(sum(expected))


# ---- 滑價與點差 ----
def test_stop_loss_fills_worse_than_the_stop_by_slippage_and_half_the_spread() -> None:
    trade = only_trade(run([FILL, STOP_LOSS], spec=make_spec(execution=SLIPPAGE)))

    exit_fill = trade.fills[-1]
    assert exit_fill.reference_price == 95.0
    assert exit_fill.price == pytest.approx(95.0 * (1 - TAKER_SLIP))
    assert trade.exit_price == pytest.approx(94.8955)
    assert trade.slippage_cost == pytest.approx(trade.contracts * 95.0 * TAKER_SLIP)
    assert trade.gross_pnl == pytest.approx(-5.0 * trade.contracts)
    assert trade.net_pnl == pytest.approx(trade.gross_pnl - trade.slippage_cost)


def test_limit_entry_and_take_profit_have_no_slippage() -> None:
    trade = only_trade(run([FILL, TAKE_PROFIT], spec=make_spec(execution=SLIPPAGE)))

    assert trade.slippage_cost == 0.0
    assert (trade.entry_price, trade.exit_price) == (100.0, 110.0)


def test_market_buy_fills_above_the_open() -> None:
    spec = make_spec(execution={"entry_order": "market", **SLIPPAGE})

    trade = only_trade(run([(101.0, 102.0, 100.5, 101.5), QUIET], spec=spec))

    assert trade.fills[0].reference_price == 101.0
    assert trade.entry_price == pytest.approx(101.0 * (1 + TAKER_SLIP))


def test_market_sell_fills_below_the_open() -> None:
    spec = make_spec(execution={"entry_order": "market", **SLIPPAGE})
    signal = make_signal(direction=TradeDirection.SHORT)

    trade = only_trade(
        run([(99.0, 99.5, 98.0, 98.5), (98.5, 99.0, 98.0, 98.5)], [signal], spec=spec)
    )

    assert trade.entry_price == pytest.approx(99.0 * (1 - TAKER_SLIP))
    # 回測結束的強制平倉是買回：成交在收盤價之上
    assert trade.exit_price == pytest.approx(98.5 * (1 + TAKER_SLIP))


def test_slippage_is_reported_separately_from_the_gross_result() -> None:
    spec = make_spec(execution={"entry_order": "market", **SLIPPAGE})

    trade = only_trade(run([(101.0, 102.0, 100.5, 101.5), TAKE_PROFIT], spec=spec))

    # 毛損益用沒有滑價的價格計算（101 → 110）；滑價只發生在市價進場那一邊
    assert trade.gross_pnl == pytest.approx(9.0 * trade.contracts)
    assert trade.slippage_cost == pytest.approx(trade.contracts * 101.0 * TAKER_SLIP)
    assert trade.net_pnl == pytest.approx(trade.gross_pnl - trade.slippage_cost)


def test_r_multiple_is_measured_from_the_actual_entry_fill() -> None:
    spec = make_spec(execution={"entry_order": "market", **SLIPPAGE})

    trade = only_trade(run([(101.0, 102.0, 100.5, 101.5), QUIET], spec=spec))

    risk_per_contract = 101.0 * (1 + TAKER_SLIP) - 95.0
    assert trade.initial_risk == pytest.approx(risk_per_contract * trade.contracts)


# ---- 資金費率 ----
def test_long_position_pays_positive_funding_at_the_settlement_time() -> None:
    # 00:30 結算：當時的價格是 101.5，名目價值 20 × 101.5 = 2,030
    result = run([FILL, QUIET, QUIET], funding=[(at(0.5), RATE)])
    trade = only_trade(result)

    assert trade.funding == pytest.approx(0.203)
    assert trade.net_pnl == pytest.approx(trade.gross_pnl - 0.203)
    assert result.funding_settlements == 1
    assert result.funding_paid == pytest.approx(0.203)


def test_short_position_receives_positive_funding() -> None:
    signal = make_signal(direction=TradeDirection.SHORT)

    trade = only_trade(
        run([SHORT_FILL, (99.0, 99.5, 98.5, 99.2), QUIET], [signal], funding=[(at(0.5), RATE)])
    )

    assert trade.funding == pytest.approx(-0.1984)
    assert trade.net_pnl == pytest.approx(trade.gross_pnl + 0.1984)


def test_long_position_receives_negative_funding() -> None:
    trade = only_trade(run([FILL, QUIET, QUIET], funding=[(at(0.5), -RATE)]))

    assert trade.funding == pytest.approx(-0.203)


def test_funding_is_charged_at_the_close_of_the_bar_that_opened_the_position() -> None:
    trade = only_trade(run([FILL, QUIET], funding=[(at(0.25), RATE)]))

    assert trade.funding == pytest.approx(20 * 101.0 * RATE)


def test_funding_before_the_entry_is_not_charged() -> None:
    result = run([QUIET, FILL, QUIET], funding=[(at(0.25), RATE)])

    assert only_trade(result).funding == 0.0
    assert result.funding_settlements == 0


def test_position_closed_in_the_bar_ending_at_the_settlement_pays_nothing() -> None:
    result = run([FILL, STOP_LOSS, QUIET], funding=[(at(0.5), RATE)])

    assert only_trade(result).funding == 0.0
    assert result.funding_settlements == 0


def test_position_closed_by_the_holding_limit_at_a_settlement_still_pays_it() -> None:
    # 持倉期限在 01:00 到：出場的市價單是看到 01:00 收盤之後才送的，01:00 結算時還持有部位
    spec = make_spec(execution={"max_holding_bars": 3})

    result = run([FILL, QUIET, QUIET, QUIET, QUIET], spec=spec, funding=[(at(1.0), RATE)])

    trade = only_trade(result)
    assert trade.exit_reason is ExitReason.TIME_LIMIT
    assert trade.exit_time == at(1.0)
    assert trade.funding == pytest.approx(20 * 101.5 * RATE)
    assert result.funding_settlements == 1


def test_every_settlement_while_holding_is_charged() -> None:
    result = run([FILL, QUIET, QUIET, QUIET], funding=[(at(0.5), RATE), (at(0.75), RATE)])

    assert result.funding_settlements == 2
    assert only_trade(result).funding == pytest.approx(2 * 0.203)


def test_funding_can_be_switched_off() -> None:
    spec = make_spec(execution={"apply_funding": False})

    result = run([FILL, QUIET, QUIET], spec=spec, funding=[(at(0.5), RATE)])

    assert only_trade(result).funding == 0.0
    assert result.funding_settlements == 0


# ---- 帳戶餘額 ----
def test_balance_changes_by_exactly_the_net_result_of_every_trade() -> None:
    spec = make_spec(
        execution={**FEES, **SLIPPAGE},
        management={"partial_targets": [{"r_multiple": 1, "fraction": 0.5}]},
    )
    rows = (
        [FILL, ONE_R, TAKE_PROFIT]
        + [QUIET] * 9  # 第 0–3 小時：分批停利之後停利
        + [FILL, STOP_LOSS]
        + [QUIET] * 10  # 第 3–6 小時：停損
        + [FILL, QUIET, QUIET]  # 第 6 小時：回測結束時強制平倉
    )
    signals = [make_signal(0.0), make_signal(3.0), make_signal(6.0)]
    funding = [(at(0.5), RATE), (at(3.25), -RATE), (at(6.5), RATE)]

    result = run(rows, signals, spec=spec, funding=funding)

    reasons = [trade.exit_reason for trade in result.trades]
    assert reasons == [ExitReason.TAKE_PROFIT, ExitReason.STOP_LOSS, ExitReason.END_OF_BACKTEST]
    assert result.funding_settlements == 3  # 三次結算時都持有部位
    total = sum(trade.net_pnl for trade in result.trades)
    assert result.final_balance == pytest.approx(10_000.0 + total, abs=1e-9)
    assert result.equity[-1].equity == pytest.approx(result.final_balance)
    for trade in result.trades:
        parts = trade.gross_pnl - trade.fees - trade.slippage_cost - trade.funding
        assert trade.net_pnl == pytest.approx(parts)
        assert trade.fees > 0


def test_costs_only_ever_reduce_the_result() -> None:
    rows = [FILL, ONE_R, STOP_LOSS]
    free = only_trade(run(rows))
    costly = only_trade(run(rows, spec=make_spec(execution={**FEES, **SLIPPAGE})))

    assert costly.r_net < free.r_net
    assert costly.r_gross == pytest.approx(free.r_gross)
