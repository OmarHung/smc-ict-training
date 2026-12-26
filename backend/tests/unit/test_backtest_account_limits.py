"""回測裡帳戶層級的風險限制：觸發之後，連已經掛著的進場單也不可以再成交。

風險限制在每一個時刻、處理完那一刻收盤的撮合 K 線與資金費率之後檢查。
情境的預設值見 `tests/fixtures/backtests.py`；這裡每筆風險是權益的 5%（一次停損虧 500）。
"""

from collections.abc import Sequence
from typing import Any

import pytest

from app.modules.backtesting.simulator import SimulationResult, simulate
from app.modules.backtesting.types import OrderOutcome, Signal
from tests.fixtures.backtests import (
    BTC,
    ETH,
    ETH_CONTRACT,
    FILL,
    QUIET,
    STOP_LOSS,
    TAKE_PROFIT,
    Row,
    at,
    make_signal,
    make_spec,
    market,
    run,
)

pytestmark = pytest.mark.unit

BTC_LOSES_EARLY = [FILL, STOP_LOSS] + [QUIET] * 10
"""BTC 在第 0 根成交、第 1 根（00:30 收盤）停損，虧掉權益的 5%。"""
ETH_FILLS_LATER = [QUIET] * 4 + [FILL, STOP_LOSS] + [QUIET] * 6
"""ETH 的進場單要到第 4 根（01:15 收盤）才有機會成交。"""
STOPS = [
    {"max_drawdown_pct": 4},
    {"max_daily_loss_pct": 4},
    {"max_consecutive_losses": 1, "consecutive_loss_cooldown_hours": 24},
]


def run_both(
    signals: Sequence[Signal],
    risk: dict[str, Any],
    *,
    btc: Sequence[Row] = BTC_LOSES_EARLY,
    eth: Sequence[Row] = ETH_FILLS_LATER,
) -> SimulationResult:
    spec = make_spec(symbols=[BTC, ETH], account={"sizing": {"risk_pct": 5}}, risk=risk)
    markets = {BTC: market(btc), ETH: market(eth, contract=ETH_CONTRACT)}
    return simulate(spec, markets, signals)


# ---- 觸發之後，掛著的進場單 ----
@pytest.mark.parametrize("risk", STOPS)
def test_resting_order_is_cancelled_once_the_account_stops_opening_positions(
    risk: dict[str, Any],
) -> None:
    # 兩張單都在 00:00 核准；BTC 在 00:30 虧掉 5%，ETH 的單這時還沒成交
    signals = [make_signal(0.0, symbol=BTC), make_signal(0.0, symbol=ETH)]

    result = run_both(signals, risk)

    assert [trade.symbol for trade in result.trades] == [BTC]
    assert result.orders == {OrderOutcome.FILLED.value: 1, OrderOutcome.RISK_LIMIT.value: 1}


def test_no_position_is_opened_after_the_drawdown_halt() -> None:
    signals = [make_signal(0.0, symbol=BTC), make_signal(0.0, symbol=ETH)]

    result = run_both(signals, {"max_drawdown_pct": 4})

    assert result.halted_at == at(0.5)
    assert all(trade.entry_time <= at(0.5) for trade in result.trades)


def test_resting_order_fills_normally_while_no_limit_is_breached() -> None:
    signals = [make_signal(0.0, symbol=BTC), make_signal(0.0, symbol=ETH)]

    result = run_both(signals, {})

    assert [trade.symbol for trade in result.trades] == [BTC, ETH]
    assert result.orders == {OrderOutcome.FILLED.value: 2}


def test_order_filled_in_the_same_bar_as_the_breach_is_kept() -> None:
    # 兩個商品都在 00:30 收盤的那一根有事：K 線看不出 BTC 的停損與 ETH 的成交誰先誰後，
    # 限制是在那一根收盤之後才檢查的，所以這一筆成交不會被收回
    signals = [make_signal(0.0, symbol=BTC), make_signal(0.0, symbol=ETH)]

    result = run_both(signals, {"max_drawdown_pct": 4}, eth=[QUIET, FILL] + [QUIET] * 10)

    assert sorted(trade.symbol for trade in result.trades) == [BTC, ETH]
    assert result.orders == {OrderOutcome.FILLED.value: 2}


def test_orders_cancelled_by_the_cooldown_do_not_come_back_when_it_ends() -> None:
    risk = {"max_consecutive_losses": 1, "consecutive_loss_cooldown_hours": 0.5}
    signals = [make_signal(0.0, symbol=BTC), make_signal(0.0, symbol=ETH)]

    # 冷卻在 01:00 結束，ETH 在 01:15 才有成交的機會——但那張單在 00:30 已經取消了
    result = run_both(signals, risk)

    assert [trade.symbol for trade in result.trades] == [BTC]


def test_new_setups_are_accepted_again_after_the_cooldown() -> None:
    risk = {"max_consecutive_losses": 1, "consecutive_loss_cooldown_hours": 0.5}
    signals = [make_signal(0.0, symbol=BTC), make_signal(1.0, symbol=ETH)]

    result = run_both(signals, risk)

    assert [trade.symbol for trade in result.trades] == [BTC, ETH]
    assert result.decisions == {"buy": 2}


# ---- 單日虧損：碰到上限之後，當天不會因為權益回升又開始開倉 ----
def test_daily_loss_limit_stays_in_force_for_the_day_after_equity_recovers() -> None:
    btc_rows = [
        FILL,  # 100 成交，收 101
        (101.0, 101.5, 96.0, 96.2),  # 收 96.2：浮動虧損是權益的 3.8%
        (96.2, 99.8, 96.0, 99.5),  # 收 99.5：浮動虧損縮小到 0.5%
        QUIET,
        QUIET,
        QUIET,
    ]
    signals = [
        make_signal(0.0, symbol=BTC),
        make_signal(0.5, symbol=ETH),  # 00:30：今天已經虧 3.8%
        make_signal(0.75, symbol=ETH),  # 00:45：同一天，權益回升了
    ]

    result = run_both(signals, {"max_daily_loss_pct": 3}, btc=btc_rows, eth=[QUIET] * 6)

    assert result.decisions == {"buy": 1, "wait:risk_limits:max_daily_loss": 2}


# ---- 已經不可能成交的進場單不占位置 ----
NEVER_FILLS_THEN_FILLS = [QUIET] * 20 + [FILL, TAKE_PROFIT] + [QUIET] * 4
"""前 20 根（到 05:00）都沒有跌到進場價；第 20 根才成交。"""


def test_setup_arriving_exactly_at_the_deadline_of_a_dead_order_is_traded() -> None:
    # 第一張單 05:00 到期：在 05:00 收盤的那一根處理完之後，它就不可能成交了
    first, second = make_signal(0.0), make_signal(5.0)

    result = run(NEVER_FILLS_THEN_FILLS, [first, second])

    assert [trade.setup_id for trade in result.trades] == [second.setup.setup_id]
    assert result.decisions == {"buy": 2}
    assert result.orders == {OrderOutcome.EXPIRED.value: 1, OrderOutcome.FILLED.value: 1}


def test_dead_order_does_not_count_toward_the_position_limit() -> None:
    spec = make_spec(symbols=[BTC, ETH], risk={"max_open_positions": 1})
    markets = {
        BTC: market(NEVER_FILLS_THEN_FILLS),
        ETH: market(NEVER_FILLS_THEN_FILLS, contract=ETH_CONTRACT),
    }

    result = simulate(spec, markets, [make_signal(0.0), make_signal(5.0, symbol=ETH)])

    assert [trade.symbol for trade in result.trades] == [ETH]
    assert result.decisions == {"buy": 2}


def test_order_can_still_fill_in_the_bar_that_closes_at_its_deadline() -> None:
    # 到期時刻 05:00 收盤的那一根（第 19 根）還算數
    rows = [QUIET] * 19 + [FILL, TAKE_PROFIT]

    result = run(rows)

    assert len(result.trades) == 1
    assert result.orders == {OrderOutcome.FILLED.value: 1}
