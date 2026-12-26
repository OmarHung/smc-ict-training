"""回測的事件迴圈：決策（規則、模型門檻、風險限制）、權益曲線、多個商品、可重現性、輸入檢查。

情境的預設值見 `tests/fixtures/backtests.py`。
"""

import math
from collections.abc import Sequence

import pytest

from app.core.timeframes import Timeframe
from app.core.trading import TradeDirection
from app.modules.backtesting.config import BacktestSpec
from app.modules.backtesting.simulator import (
    ModelFilter,
    SimulationResult,
    SymbolMarket,
    simulate,
)
from app.modules.backtesting.types import ExitReason, Signal
from app.modules.setups.types import SetupStatus
from tests.fixtures.backtests import (
    BTC,
    CONTRACT,
    ETH,
    ETH_CONTRACT,
    FILL,
    QUIET,
    STOP_LOSS,
    TAKE_PROFIT,
    Row,
    at,
    hour_of,
    make_signal,
    make_spec,
    market,
    only_trade,
    run,
)
from tests.fixtures.bars import ohlc_bars

pytestmark = pytest.mark.unit

LOSS_THEN_SETUP = [FILL, STOP_LOSS] + [QUIET] * 10 + [FILL, QUIET]
"""第 0 小時的 Setup 在 00:30 停損；第 3 小時（第 12 根）又有一次成交的機會。"""
SHALLOW_FILL: Row = (102.0, 103.0, 99.95, 100.5)


def run_two(
    btc_rows: Sequence[Row],
    eth_rows: Sequence[Row],
    signals: Sequence[Signal],
    *,
    spec: BacktestSpec | None = None,
) -> SimulationResult:
    markets = {BTC: market(btc_rows), ETH: market(eth_rows, contract=ETH_CONTRACT)}
    return simulate(spec or make_spec(symbols=[BTC, ETH]), markets, signals)


# ---- 模型門檻 ----
def test_setup_scoring_above_the_threshold_is_traded_and_keeps_its_score() -> None:
    signal = make_signal()
    model = ModelFilter("xgb", 0.6, {signal.setup.setup_id: 0.7})

    result = run([FILL, TAKE_PROFIT], [signal], model_filter=model)

    assert only_trade(result).scores == {"xgb": 0.7}
    assert result.decisions == {"buy": 1}


@pytest.mark.parametrize("score", [0.59, None, math.nan])
def test_setup_without_a_passing_score_is_not_traded(score: float | None) -> None:
    signal = make_signal()
    model = ModelFilter("xgb", 0.6, {signal.setup.setup_id: score})

    result = run([FILL, TAKE_PROFIT], [signal], model_filter=model)

    assert result.trades == ()
    assert result.decisions == {"reject:model_filter": 1}


def test_setup_the_model_never_scored_is_not_traded() -> None:
    result = run([FILL, TAKE_PROFIT], model_filter=ModelFilter("xgb", 0.6, {}))

    assert result.decisions == {"reject:model_filter": 1}


def test_model_cannot_rescue_a_setup_the_rules_rejected() -> None:
    signal = make_signal(status=SetupStatus.REJECTED)
    model = ModelFilter("xgb", 0.6, {signal.setup.setup_id: 0.99})

    result = run([FILL, TAKE_PROFIT], [signal], model_filter=model)

    assert result.trades == ()
    assert result.decisions == {"reject:setup_rules": 1}


def test_model_filter_only_ever_removes_trades_from_the_rule_strategy() -> None:
    signals = [make_signal(0.0), make_signal(3.0)]
    rows = [FILL, TAKE_PROFIT] + [QUIET] * 10 + [FILL, TAKE_PROFIT]
    model = ModelFilter(
        "xgb", 0.6, {signals[0].setup.setup_id: 0.2, signals[1].setup.setup_id: 0.9}
    )

    baseline = run(rows, signals)
    filtered = run(rows, signals, model_filter=model)

    assert [trade.setup_id for trade in baseline.trades] == [s.setup.setup_id for s in signals]
    assert [trade.setup_id for trade in filtered.trades] == [signals[1].setup.setup_id]


# ---- 規則與市場狀態 ----
def test_setup_the_rule_engine_rejected_is_counted_but_not_traded() -> None:
    result = run([FILL, QUIET], [make_signal(status=SetupStatus.EXCLUDED)])

    assert result.signals == 1
    assert result.trades == ()
    assert result.decisions == {"reject:setup_rules": 1}


def test_setup_outside_the_configured_market_conditions_is_rejected() -> None:
    spec = make_spec(decision={"filters": {"directions": ["short"]}})

    result = run([FILL, QUIET], spec=spec)

    assert result.decisions == {"reject:market_conditions": 1}


def test_long_and_short_setups_become_buy_and_sell_decisions() -> None:
    signals = [make_signal(0.0), make_signal(3.0, direction=TradeDirection.SHORT)]

    result = run([FILL, TAKE_PROFIT] + [QUIET] * 12, signals)

    assert result.decisions == {"buy": 1, "sell": 1}


# ---- 風險限制 ----
def test_second_setup_on_a_symbol_waits_while_the_first_is_still_working() -> None:
    held = run([FILL, QUIET, QUIET, QUIET], [make_signal(0.0), make_signal(0.5)])
    pending = run([QUIET] * 4, [make_signal(0.0), make_signal(0.5)])

    assert held.decisions == {"buy": 1, "wait:risk_limits:symbol_exposure": 1}
    assert pending.decisions == {"buy": 1, "wait:risk_limits:symbol_exposure": 1}
    assert len(held.trades) == 1


def test_symbol_can_be_traded_again_after_the_position_is_closed() -> None:
    result = run(LOSS_THEN_SETUP, [make_signal(0.0), make_signal(3.0)])

    assert result.decisions == {"buy": 2}
    assert [trade.exit_reason for trade in result.trades] == [
        ExitReason.STOP_LOSS,
        ExitReason.END_OF_BACKTEST,
    ]


def test_open_position_limit_counts_positions_across_symbols() -> None:
    spec = make_spec(symbols=[BTC, ETH], risk={"max_open_positions": 1})
    signals = [make_signal(0.0), make_signal(0.25, symbol=ETH)]

    result = run_two([FILL, QUIET, QUIET], [QUIET, FILL, QUIET], signals, spec=spec)

    assert result.decisions == {"buy": 1, "wait:risk_limits:max_open_positions": 1}
    assert [trade.symbol for trade in result.trades] == [BTC]


def test_trading_pauses_after_consecutive_losses_until_the_cooldown_ends() -> None:
    spec = make_spec(risk={"max_consecutive_losses": 1, "consecutive_loss_cooldown_hours": 2})
    signals = [make_signal(0.0), make_signal(1.0), make_signal(3.0)]

    result = run(LOSS_THEN_SETUP, signals, spec=spec)

    assert result.decisions == {"buy": 2, "wait:risk_limits:consecutive_losses": 1}
    assert [trade.detected_at for trade in result.trades] == [at(0.0), at(3.0)]


def test_daily_loss_limit_blocks_new_trades_until_the_next_utc_day() -> None:
    spec = make_spec(risk={"max_daily_loss_pct": 0.5})
    rows = [FILL, STOP_LOSS] + [QUIET] * 94 + [FILL, QUIET]
    signals = [make_signal(0.0), make_signal(3.0), make_signal(24.0)]

    result = run(rows, signals, spec=spec)

    assert result.decisions == {"buy": 2, "wait:risk_limits:max_daily_loss": 1}
    assert [trade.detected_at for trade in result.trades] == [at(0.0), at(24.0)]
    assert result.halted_at is None


def test_drawdown_limit_stops_new_trades_for_the_rest_of_the_backtest() -> None:
    spec = make_spec(risk={"max_drawdown_pct": 0.5})
    rows = [FILL, STOP_LOSS] + [QUIET] * 94 + [FILL, QUIET]
    signals = [make_signal(0.0), make_signal(3.0), make_signal(24.0)]

    result = run(rows, signals, spec=spec)

    assert result.decisions == {"buy": 1, "wait:risk_limits:max_drawdown": 2}
    assert result.halted_at == at(hour_of(1))
    assert len(result.trades) == 1


def test_risk_limits_do_not_close_a_position_that_is_already_open() -> None:
    # 風險限制只管「能不能開新倉」；已經持有的部位照原本的停損停利走完
    spec = make_spec(symbols=[BTC, ETH], risk={"max_drawdown_pct": 0.5})
    signals = [make_signal(0.0), make_signal(0.0, symbol=ETH)]

    result = run_two([FILL, STOP_LOSS, QUIET], [FILL, QUIET, TAKE_PROFIT], signals, spec=spec)

    assert result.halted_at == at(hour_of(1))
    assert [(trade.symbol, trade.exit_reason) for trade in result.trades] == [
        (BTC, ExitReason.STOP_LOSS),
        (ETH, ExitReason.TAKE_PROFIT),
    ]


# ---- 權益 ----
def test_equity_curve_has_one_point_per_bar_close() -> None:
    result = run([FILL, QUIET, TAKE_PROFIT])

    assert [point.time for point in result.equity] == [at(hour_of(index)) for index in range(3)]
    # 持有 20 張：收盤 101 → 未實現 +20；收盤 101.5 → +30；最後停利出場
    assert [point.balance for point in result.equity] == pytest.approx([10_000, 10_000, 10_200])
    assert [point.equity for point in result.equity] == pytest.approx([10_020, 10_030, 10_200])
    assert result.final_balance == pytest.approx(10_200.0)


def test_last_equity_point_reflects_the_forced_close() -> None:
    result = run([FILL, QUIET], spec=make_spec(execution={"taker_fee_pct": 0.05}))

    last = result.equity[-1]
    assert last.time == at(hour_of(1))
    assert last.balance == last.equity == pytest.approx(result.final_balance)
    assert len(result.equity) == 2


def test_new_order_is_sized_from_equity_including_open_losses() -> None:
    # BTC 持有 20 張、收盤 97 → 未實現 −60，權益 9,940 → ETH 的風險預算 99.4 → 19.88 張
    signals = [make_signal(0.0), make_signal(0.5, symbol=ETH)]

    result = run_two(
        [FILL, (101.0, 101.5, 96.5, 97.0), QUIET, QUIET],
        [QUIET, QUIET, FILL, QUIET],
        signals,
    )

    sizes = {trade.symbol: trade.contracts for trade in result.trades}
    assert sizes == pytest.approx({BTC: 20.0, ETH: 19.88})


def test_backtest_stops_when_the_account_is_wiped_out() -> None:
    # 500 張（保證金用滿）遇到跳空到 79：虧 10,500，超過全部資金。沒有強平機制，餘額會是負的
    signals = [make_signal(stop_loss=99.9), make_signal(1.0)]
    rows = [SHALLOW_FILL, (79.0, 80.0, 78.0, 79.5), QUIET, QUIET, FILL, QUIET]

    result = run(rows, signals)

    assert result.depleted_at == at(hour_of(1))
    assert result.final_balance == pytest.approx(-500.0)
    assert result.signals == 1  # 第二個 Setup 沒有機會被處理
    assert result.equity[-1].time == at(hour_of(1))


# ---- 多個商品與順序 ----
def test_trades_are_numbered_in_the_order_they_close() -> None:
    signals = [make_signal(0.0), make_signal(0.0, symbol=ETH)]

    result = run_two([FILL, QUIET, TAKE_PROFIT], [FILL, STOP_LOSS, QUIET], signals)

    assert [(trade.sequence, trade.symbol) for trade in result.trades] == [(1, ETH), (2, BTC)]


def test_same_inputs_give_the_same_result() -> None:
    signals = [make_signal(0.0), make_signal(0.0, symbol=ETH), make_signal(3.0)]
    btc, eth = LOSS_THEN_SETUP, [FILL, QUIET, TAKE_PROFIT] + [QUIET] * 11
    spec = make_spec(symbols=[BTC, ETH], execution={"taker_fee_pct": 0.05, "slippage_pct": 0.02})

    first = run_two(btc, eth, signals, spec=spec)
    again = run_two(btc, eth, signals, spec=spec)

    assert first == again
    assert len(first.trades) == 3


def test_result_does_not_depend_on_the_order_the_inputs_are_given_in() -> None:
    signals = [make_signal(0.0), make_signal(0.0, symbol=ETH), make_signal(3.0)]
    spec = make_spec(symbols=[BTC, ETH], risk={"max_open_positions": 1})
    btc, eth = market(LOSS_THEN_SETUP), market([FILL, QUIET] * 7, contract=ETH_CONTRACT)

    forward = simulate(spec, {BTC: btc, ETH: eth}, signals)
    backward = simulate(spec, {ETH: eth, BTC: btc}, signals[::-1])

    assert forward == backward


# ---- 範圍 ----
def test_nothing_before_the_start_of_the_backtest_is_used() -> None:
    spec = make_spec(start="2026-03-02T01:00:00Z")
    rows = [FILL, STOP_LOSS, QUIET, QUIET, FILL, QUIET]

    result = run(rows, [make_signal(0.0), make_signal(1.0)], spec=spec)

    assert result.signals == 1
    assert only_trade(result).detected_at == at(1.0)
    assert result.equity[0].time == at(hour_of(4))


def test_position_still_open_at_the_end_is_closed_at_the_last_bar_inside_the_range() -> None:
    spec = make_spec(end="2026-03-02T01:00:00Z")

    trade = only_trade(run([FILL, QUIET, QUIET, QUIET, STOP_LOSS, QUIET], spec=spec))

    assert trade.exit_reason is ExitReason.END_OF_BACKTEST
    assert trade.exit_time == at(1.0)
    assert trade.exit_price == 101.5


def test_setup_detected_at_the_end_is_not_traded() -> None:
    spec = make_spec(end="2026-03-02T01:00:00Z")

    result = run([QUIET] * 4 + [FILL, QUIET], [make_signal(1.0)], spec=spec)

    assert result.signals == 0
    assert result.orders == {}


def test_backtest_without_setups_keeps_the_starting_balance() -> None:
    result = run([QUIET, QUIET], [])

    assert result.trades == ()
    assert result.final_balance == 10_000.0
    assert [point.equity for point in result.equity] == [10_000.0, 10_000.0]


def test_backtest_without_any_data_reports_the_starting_point() -> None:
    result = run([], [])

    assert [(point.time, point.equity) for point in result.equity] == [(at(0.0), 10_000.0)]


# ---- 進度與輸入檢查 ----
def test_progress_callback_is_called_and_can_abort_the_run() -> None:
    calls: list[int] = []
    spec = make_spec()
    markets = {BTC: market([FILL, QUIET])}

    simulate(spec, markets, [make_signal()], tick=lambda: calls.append(1))

    def abort() -> None:
        raise RuntimeError("stop")

    assert calls == [1]
    with pytest.raises(RuntimeError, match="stop"):
        simulate(spec, markets, [make_signal()], tick=abort)


def test_bars_of_the_wrong_timeframe_are_refused() -> None:
    markets = {BTC: market([FILL, QUIET], timeframe=Timeframe.M5)}

    with pytest.raises(ValueError, match="撮合 K 線必須是 15m"):
        simulate(make_spec(), markets, [])


def test_bars_out_of_order_are_refused() -> None:
    bars = ohlc_bars([FILL, QUIET])
    markets = {BTC: SymbolMarket(CONTRACT, bars[::-1])}

    with pytest.raises(ValueError, match="依時間遞增"):
        simulate(make_spec(), markets, [])


def test_setup_for_a_symbol_without_market_data_is_refused() -> None:
    with pytest.raises(ValueError, match="沒有市場資料"):
        run([FILL, QUIET], [make_signal(symbol=ETH)])
