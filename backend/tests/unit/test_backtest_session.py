"""不強制平倉的模擬（`simulate_session`）：模擬交易每次用它從頭重算到最新的時刻。

與回測（`simulate`）用的是同一個事件迴圈與同一個撮合器，只有三點不同：

- 結束時還持有的部位、還沒成交的進場單都保留下來（除非這是最後一次）。
- 剛好在最後一刻成立的 Setup 也會做決策（回測不處理它：之後已經沒有 K 線可以成交）。
- 每一個決策、每一張進場單的結局、每一次資金費率的收付都逐筆留下來。

情境的預設值見 `tests/fixtures/backtests.py`；隨機的情境見 `tests/fixtures/sessions.py`。
"""

from collections.abc import Sequence
from datetime import datetime
from typing import Any

import pytest

from app.core.timeframes import Timeframe
from app.modules.backtesting.config import BacktestSpec
from app.modules.backtesting.simulator import (
    SessionSimulation,
    SymbolMarket,
    simulate,
    simulate_session,
)
from app.modules.backtesting.types import ExitReason, OrderOutcome, Signal
from app.modules.decision.engine import Action
from app.modules.setups.types import SetupStatus
from tests.fixtures.backtests import (
    BTC,
    CONTRACT,
    FILL,
    QUIET,
    TAKE_PROFIT,
    Row,
    at,
    make_signal,
    make_spec,
    market,
)
from tests.fixtures.bars import BAR_START
from tests.fixtures.sessions import BAR_COUNT, COSTS, CUTS, RISK, SEEDS, scenario, session_at

pytestmark = pytest.mark.unit

M15 = Timeframe.M15
SHALLOW_FILL: Row = (102.0, 103.0, 99.95, 100.5)
GAP_DOWN: Row = (79.0, 80.0, 78.0, 79.5)


def ending_after(bars: int, **changes: Any) -> BacktestSpec:
    """在第 `bars` 根 15 分鐘 K 線收盤的那一刻結束的設定。"""
    end = BAR_START + bars * M15.delta
    return make_spec(end=end.isoformat(), **changes)


def run_session(
    rows: Sequence[Row],
    signals: Sequence[Signal] | None = None,
    *,
    spec: BacktestSpec | None = None,
    is_final: bool = False,
    funding: Sequence[tuple[datetime, float]] = (),
) -> SessionSimulation:
    used = spec or ending_after(len(rows))
    markets = {BTC: market(rows, funding=tuple(funding))}
    return simulate_session(
        used, markets, [make_signal()] if signals is None else signals, is_final=is_final
    )


# ---- 結束時還沒了結的 ----
def test_position_still_open_at_the_end_is_kept_and_marked_to_the_last_close() -> None:
    session = run_session([FILL, QUIET])

    assert session.result.trades == ()
    assert len(session.open_positions) == 1
    position = session.open_positions[0]
    assert (position.symbol, position.setup_id) == (BTC, make_signal().setup.setup_id)
    assert (position.entry_price, position.contracts, position.initial_contracts) == (100, 20, 20)
    assert (position.stop_loss, position.take_profit) == (95, 110)
    assert position.entry_time == at(0.25)
    assert position.mark_price == 101.5
    assert position.unrealized_pnl == pytest.approx(30.0)
    assert position.initial_risk == pytest.approx(100.0)
    assert [fill.kind for fill in position.fills] == ["entry"]
    assert (session.balance, session.equity) == (10_000, pytest.approx(10_030.0))


def test_entry_order_that_has_not_filled_stays_on_the_book() -> None:
    session = run_session([QUIET, QUIET])

    assert session.open_positions == ()
    assert [ticket.price for ticket in session.pending_orders] == [100]
    assert session.order_events == ()
    assert session.result.orders == {}


def test_backtest_of_the_same_range_closes_the_position_instead() -> None:
    spec = ending_after(2)
    markets = {BTC: market([FILL, QUIET])}

    backtest = simulate(spec, markets, [make_signal()])

    assert [trade.exit_reason for trade in backtest.trades] == [ExitReason.END_OF_BACKTEST]


def test_final_run_closes_positions_and_cancels_orders_like_a_backtest() -> None:
    session = run_session([FILL, QUIET], is_final=True)

    assert [trade.exit_reason for trade in session.result.trades] == [ExitReason.END_OF_BACKTEST]
    assert session.open_positions == ()
    assert session.pending_orders == ()
    assert session.equity == session.balance == pytest.approx(10_030.0)


def test_final_run_closes_at_the_end_even_when_no_bar_closed_at_that_moment() -> None:
    # 第三根 K 線缺漏：資料完整到 0.75 小時，但最後一個事件在 0.5 小時。
    # 停止是發生在 0.75 小時的事——寫在更早的時刻等於改寫已經記錄的歷史
    spec = ending_after(3)

    session = run_session([FILL, QUIET], spec=spec, is_final=True)

    (trade,) = session.result.trades
    assert trade.exit_reason is ExitReason.END_OF_BACKTEST
    assert trade.exit_time == spec.end == at(0.75)
    assert trade.fills[-1].time == spec.end
    assert trade.fills[-1].reference_price == 101.5  # 最後一根的收盤價
    assert session.result.equity[-1].time == spec.end
    assert session.equity == session.balance == pytest.approx(10_030.0)


def test_orders_cancelled_by_the_final_run_are_dated_at_the_end() -> None:
    spec = ending_after(3)

    session = run_session([QUIET, QUIET], spec=spec, is_final=True)

    assert [(event.time, event.outcome) for event in session.order_events] == [
        (spec.end, OrderOutcome.END_OF_BACKTEST)
    ]


def test_account_that_runs_out_of_equity_is_closed_out_at_that_moment_not_at_the_end() -> None:
    signals = [make_signal(stop_loss=99.9), make_signal(1.0)]
    rows = [SHALLOW_FILL, GAP_DOWN, QUIET, QUIET, FILL, QUIET]

    session = run_session(rows, signals, is_final=True)

    assert session.result.depleted_at == at(0.5)
    assert session.result.equity[-1].time == at(0.5)
    assert all(trade.exit_time <= at(0.5) for trade in session.result.trades)


def test_backtest_still_closes_at_its_last_bar() -> None:
    # 回測的行為不變：強制平倉記在最後一根 K 線收盤的時刻
    spec = ending_after(3)

    backtest = simulate(spec, {BTC: market([FILL, QUIET])}, [make_signal()])

    assert [trade.exit_time for trade in backtest.trades] == [at(0.5)]


def test_account_that_runs_out_of_equity_is_closed_out_even_when_not_final() -> None:
    # 500 張（保證金用滿）遇到跳空到 79：虧損超過全部資金，帳戶到此為止
    signals = [make_signal(stop_loss=99.9), make_signal(1.0)]
    rows = [SHALLOW_FILL, GAP_DOWN, QUIET, QUIET, FILL, QUIET]

    session = run_session(rows, signals)

    assert session.result.depleted_at == at(0.5)
    assert session.open_positions == ()
    assert session.pending_orders == ()
    assert len(session.decisions) == 1


# ---- 最後一刻成立的 Setup ----
def test_setup_detected_at_the_last_moment_is_decided_and_its_order_waits() -> None:
    late = make_signal(0.5)

    session = run_session([QUIET, QUIET], [late])

    assert [(record.time, record.decision.action) for record in session.decisions] == [
        (at(0.5), Action.BUY)
    ]
    assert [ticket.setup.setup_id for ticket in session.pending_orders] == [late.setup.setup_id]


def test_backtest_ignores_a_setup_detected_at_its_end() -> None:
    spec = ending_after(2)

    backtest = simulate(spec, {BTC: market([QUIET, QUIET])}, [make_signal(0.5)])

    assert backtest.signals == 0


# ---- 逐筆紀錄 ----
def test_every_decision_is_recorded_with_the_prices_and_checks_behind_it() -> None:
    accepted, refused = make_signal(), make_signal(1.0, status=SetupStatus.REJECTED)

    session = run_session([FILL, TAKE_PROFIT, QUIET, QUIET, QUIET], [accepted, refused])

    first, second = session.decisions
    assert (first.time, first.signal, first.decision.action) == (at(0.0), accepted, Action.BUY)
    assert (first.entry_price, first.stop_loss, first.take_profit) == (100, 95, 110)
    assert first.decision.size is not None and first.decision.size.contracts == 20
    assert first.decision.checks[0].name == "setup_rules"
    assert all(check.passed for check in first.decision.checks)
    assert (second.time, second.decision.action) == (at(1.0), Action.REJECT)
    assert second.decision.reason == "setup_rules"
    assert second.decision.checks[-1].passed is False


def test_outcome_of_each_entry_order_is_recorded_when_it_happens() -> None:
    filled, expired = make_signal(), make_signal(6.0)
    rows = [FILL, TAKE_PROFIT] + [QUIET] * 46

    session = run_session(rows, [filled, expired])

    assert [(event.time, event.setup_id, event.outcome) for event in session.order_events] == [
        (at(0.25), filled.setup.setup_id, OrderOutcome.FILLED),
        (at(11.0), expired.setup.setup_id, OrderOutcome.EXPIRED),
    ]


def test_orders_cancelled_by_the_final_run_are_recorded_too() -> None:
    session = run_session([QUIET, QUIET], is_final=True)

    assert [(event.time, event.outcome) for event in session.order_events] == [
        (at(0.5), OrderOutcome.END_OF_BACKTEST)
    ]


def test_funding_paid_by_an_open_position_is_recorded_per_settlement() -> None:
    rows = [FILL] + [QUIET] * 7
    spec = ending_after(len(rows), execution={"max_holding_bars": 96})

    session = run_session(rows, spec=spec, funding=[(at(1.0), 0.001), (at(1.5), -0.002)])

    setup_id = make_signal().setup.setup_id
    # 名目價值 = 20 張 × 101.5；費率為正時多單支付
    assert [
        (event.time, event.setup_id, event.rate, pytest.approx(event.payment))
        for event in session.funding_events
    ] == [(at(1.0), setup_id, 0.001, 2.03), (at(1.5), setup_id, -0.002, -4.06)]
    assert session.open_positions[0].funding == pytest.approx(-2.03)
    assert session.balance == pytest.approx(10_002.03)


def test_account_state_is_reported_as_of_the_last_moment() -> None:
    session = run_session([FILL, QUIET])

    assert session.as_of == at(0.5)
    assert session.used_margin == pytest.approx(20 * 100 / 5)
    assert [(item.symbol, item.is_pending) for item in session.exposures] == [(BTC, False)]
    assert session.risk_state.peak_equity == pytest.approx(10_030.0)
    assert session.result.equity[-1].time == at(0.5)
    assert session.result.equity[-1].equity == pytest.approx(10_030.0)


# ---- 重算時，過去不可以改變 ----
@pytest.mark.parametrize("seed", SEEDS)
def test_everything_already_recorded_stays_the_same_when_more_bars_arrive(seed: int) -> None:
    bars, signals = scenario(seed)
    full = session_at(bars, signals, BAR_COUNT)
    assert full.result.trades, "情境裡應該有交易，否則這個測試沒有檢查到任何東西"

    for cut in CUTS:
        earlier = session_at(bars, signals, cut)
        moment = earlier.as_of

        assert earlier.decisions == tuple(r for r in full.decisions if r.time <= moment)
        assert earlier.order_events == tuple(e for e in full.order_events if e.time <= moment)
        assert earlier.funding_events == tuple(e for e in full.funding_events if e.time <= moment)
        assert earlier.result.trades == tuple(
            trade for trade in full.result.trades if trade.exit_time <= moment
        )
        assert earlier.result.equity == tuple(
            point for point in full.result.equity if point.time <= moment
        )


@pytest.mark.parametrize("seed", SEEDS)
def test_position_open_at_a_cut_carries_the_fills_it_will_still_have_later(seed: int) -> None:
    bars, signals = scenario(seed)
    full = session_at(bars, signals, BAR_COUNT)
    later_fills = {trade.setup_id: trade.fills for trade in full.result.trades}
    later_fills.update({item.setup_id: item.fills for item in full.open_positions})

    for cut in CUTS:
        earlier = session_at(bars, signals, cut)
        for position in earlier.open_positions:
            known = later_fills[position.setup_id]
            assert position.fills == known[: len(position.fills)]


@pytest.mark.parametrize("seed", SEEDS)
def test_final_run_gives_the_trades_and_equity_of_a_backtest_of_the_same_range(seed: int) -> None:
    bars, signals = scenario(seed)
    end = bars[-1].close_time
    spec = make_spec(end=end.isoformat(), execution=COSTS, risk=RISK)
    markets = {BTC: SymbolMarket(CONTRACT, bars)}
    known = [signal for signal in signals if signal.setup.detected_at < end]

    final = simulate_session(spec, markets, known, is_final=True)
    backtest = simulate(spec, markets, known)

    assert final.result == backtest
    assert final.open_positions == ()


def test_final_run_differs_from_a_backtest_only_by_the_order_placed_at_the_last_moment() -> None:
    last = make_signal(0.5)
    spec = ending_after(2)
    markets = {BTC: market([QUIET, QUIET])}

    final = simulate_session(spec, markets, [last], is_final=True)
    backtest = simulate(spec, markets, [last])

    assert (final.result.trades, final.result.equity) == (backtest.trades, backtest.equity)
    assert final.result.orders == {"end_of_backtest": 1}
    assert backtest.orders == {}


def test_signal_after_the_end_is_refused() -> None:
    with pytest.raises(ValueError, match="之後才成立"):
        run_session([QUIET, QUIET], [make_signal(1.0)])
