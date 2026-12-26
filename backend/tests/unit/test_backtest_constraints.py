"""回測的下單限制：價格與數量的最小單位、最小下單數量、槓桿與保證金、成交量上限（部分成交）。

情境的預設值見 `tests/fixtures/backtests.py`：資金 10,000、槓桿 5 倍、每筆風險 1%。
"""

import pytest

from app.core.timeframes import Timeframe
from app.modules.backtesting.broker import Broker, OrderTicket
from app.modules.backtesting.config import (
    BreakEven,
    EntryOrderType,
    ExecutionConfig,
    ManagementConfig,
)
from app.modules.backtesting.simulator import simulate
from app.modules.backtesting.types import ExitReason, OrderOutcome, Signal
from app.modules.risk_management.contract import ContractSpec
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
    make_signal,
    make_spec,
    market,
    only_trade,
    run,
)
from tests.fixtures.bars import ohlc_bars

pytestmark = pytest.mark.unit

# 跌破 100 成交，但沒有碰到 99.9 的停損
SHALLOW_FILL: Row = (102.0, 103.0, 99.95, 100.5)
ONE_R: Row = (101.0, 106.0, 100.5, 105.5)


# ---- 價格與數量的最小單位 ----
def test_order_prices_are_rounded_to_the_tick_size() -> None:
    signal = make_signal(entry_price=100.004, stop_loss=95.006, take_profit=110.004)

    trade = only_trade(run([FILL, TAKE_PROFIT], [signal]))

    assert trade.entry_price == 100.0
    assert trade.stop_loss == 95.01
    assert trade.take_profit == 110.0
    assert trade.exit_price == 110.0


def test_contracts_are_rounded_down_to_the_lot_size() -> None:
    # 風險 6 → 100 ÷ 6 = 16.67 張；數量最小單位 0.5 → 16.5 張
    contract = ContractSpec(BTC, 1.0, 0.01, 0.5, 0.5, 100.0)

    trade = only_trade(run([FILL, QUIET], [make_signal(stop_loss=94.0)], contract=contract))

    assert trade.contracts == 16.5
    assert trade.initial_risk == pytest.approx(99.0)


def test_contract_size_scales_the_notional_and_the_profit() -> None:
    # 一張 = 0.01 單位：風險 100 ÷ (5 × 0.01) = 2,000 張，名目 2,000
    contract = ContractSpec(BTC, 0.01, 0.01, 0.01, 0.01, 100.0)

    trade = only_trade(run([FILL, TAKE_PROFIT], contract=contract))

    assert trade.contracts == pytest.approx(2_000.0)
    assert trade.notional == pytest.approx(2_000.0)
    assert trade.gross_pnl == pytest.approx(200.0)


def test_order_below_the_minimum_size_is_rejected() -> None:
    # 資金 0.4 → 風險 0.004 → 0.0008 張，不到最小下單數量 0.01 張
    result = run([FILL, QUIET], spec=make_spec(account={"initial_equity": 0.4}))

    assert result.trades == ()
    assert result.decisions == {"reject:position_size": 1}
    assert result.orders == {}


# ---- 槓桿與保證金 ----
def test_position_is_capped_by_the_margin_the_account_has() -> None:
    # 停損只有 0.1：依風險要 1,000 張（名目 100,000），但 10,000 × 5 倍只買得起 500 張
    signal = make_signal(stop_loss=99.9)

    trade = only_trade(run([SHALLOW_FILL, QUIET], [signal]))

    assert trade.contracts == pytest.approx(500.0)
    assert trade.notional == pytest.approx(50_000.0)
    assert trade.initial_risk == pytest.approx(50.0)


def test_leverage_above_the_exchange_limit_is_rejected() -> None:
    contract = ContractSpec(BTC, 1.0, 0.01, 0.01, 0.01, 3.0)

    result = run([FILL, QUIET], contract=contract)

    assert result.trades == ()
    assert result.decisions == {"reject:risk_limits:max_leverage": 1}


def test_second_symbol_cannot_use_margin_that_is_already_committed() -> None:
    # BTC 的單用掉全部保證金（500 張 × 100 ÷ 5 = 10,000）；ETH 沒有保證金可用
    spec = make_spec(symbols=[BTC, ETH])
    signals = [make_signal(stop_loss=99.9), make_signal(0.25, symbol=ETH)]
    markets = {
        BTC: market([QUIET, QUIET, QUIET]),
        ETH: market([QUIET, FILL, QUIET], contract=ETH_CONTRACT),
    }

    result = simulate(spec, markets, signals)

    assert result.decisions == {"buy": 1, "reject:position_size": 1}
    assert result.trades == ()


# ---- 成交量上限 ----
def test_order_larger_than_the_volume_cap_is_partially_filled() -> None:
    # 那一根成交量 100、最多吃 10% → 只成交 10 張，剩下的取消
    spec = make_spec(execution={"max_participation_pct": 10})

    result = run([FILL, STOP_LOSS], spec=spec, volume=100)
    trade = only_trade(result)

    assert result.orders == {OrderOutcome.PARTIALLY_FILLED.value: 1}
    assert trade.contracts == pytest.approx(10.0)
    assert trade.initial_risk == pytest.approx(50.0)
    assert trade.net_pnl == pytest.approx(-50.0)


def test_order_waits_when_the_bar_is_too_thin_to_fill_the_minimum_size() -> None:
    # 第 0 根的成交量只夠 0.005 張（不到最小下單數量）→ 等下一根
    spec = make_spec(execution={"max_participation_pct": 10})

    result = run([FILL, FILL, QUIET], spec=spec, volume=[0.05, 1_000, 1_000])
    trade = only_trade(result)

    assert result.orders == {OrderOutcome.FILLED.value: 1}
    assert trade.contracts == pytest.approx(20.0)
    assert trade.fills[0].time == ohlc_bars([FILL, FILL])[1].close_time


def test_volume_cap_is_ignored_unless_it_is_configured() -> None:
    result = run([FILL, QUIET], volume=0.001)

    assert only_trade(result).contracts == pytest.approx(20.0)


def test_exit_larger_than_the_volume_cap_is_counted_but_still_filled() -> None:
    # 出場一律假設全部成交；超過成交量上限的次數另外記下來，讓人知道這個假設用了幾次
    spec = make_spec(execution={"max_participation_pct": 10})

    result = run([FILL, STOP_LOSS], spec=spec, volume=[1_000, 50])
    trade = only_trade(result)

    assert trade.exit_reason is ExitReason.STOP_LOSS
    assert trade.fills[-1].contracts == pytest.approx(20.0)
    assert result.exits_over_participation == 1


# ---- 撮合器的帳戶 ----
def make_broker(management: ManagementConfig = ManagementConfig()) -> Broker:
    execution = ExecutionConfig(
        timeframe=Timeframe.M15, maker_fee_pct=0, taker_fee_pct=0, slippage_pct=0, spread_pct=0
    )
    return Broker(
        execution=execution,
        management=management,
        leverage=5.0,
        initial_equity=10_000.0,
        specs={BTC: CONTRACT, ETH: ETH_CONTRACT},
    )


def ticket(signal: Signal, contracts: float) -> OrderTicket:
    setup = signal.setup
    return OrderTicket(
        signal=signal,
        order_type=EntryOrderType.LIMIT,
        price=setup.entry_price,
        stop_loss=setup.stop_loss,
        take_profit=setup.take_profit,
        contracts=contracts,
        risk_amount=contracts * setup.risk,
        created_at=setup.detected_at,
        deadline=setup.expires_at,
    )


def test_fill_is_refused_when_the_account_no_longer_has_the_margin() -> None:
    # BTC 400 張占用 8,000；權益 10,400，剩 2,400，不夠 ETH 150 張需要的 3,000
    broker = make_broker()
    fill_bar, quiet_bar = ohlc_bars([FILL, QUIET])
    broker.submit(ticket(make_signal(), 400.0))
    broker.on_bar(BTC, fill_bar)
    broker.submit(ticket(make_signal(symbol=ETH), 150.0))

    trade = broker.on_bar(ETH, fill_bar)

    assert trade is None
    assert broker.outcomes == {
        OrderOutcome.FILLED.value: 1,
        OrderOutcome.INSUFFICIENT_MARGIN.value: 1,
    }
    assert broker.used_margin() == pytest.approx(8_000.0)
    assert broker.on_bar(ETH, quiet_bar) is None


def test_pending_order_reserves_margin_and_counts_as_exposure() -> None:
    broker = make_broker()

    broker.submit(ticket(make_signal(), 20.0))

    (exposure,) = broker.exposures()
    assert exposure.is_pending
    assert (exposure.symbol, exposure.notional, exposure.risk_amount) == (BTC, 2_000.0, 100.0)
    assert broker.used_margin() == pytest.approx(400.0)


def test_open_position_reports_its_remaining_risk() -> None:
    broker = make_broker()
    broker.submit(ticket(make_signal(), 20.0))

    broker.on_bar(BTC, ohlc_bars([FILL])[0])

    (exposure,) = broker.exposures()
    assert not exposure.is_pending
    assert exposure.risk_amount == pytest.approx(100.0)
    assert broker.equity() == pytest.approx(10_020.0)
    assert broker.balance == 10_000.0


def test_position_protected_by_a_break_even_stop_carries_no_risk() -> None:
    broker = make_broker(ManagementConfig(break_even=BreakEven(trigger_r=1.0)))
    broker.submit(ticket(make_signal(), 20.0))
    fill_bar, one_r_bar = ohlc_bars([FILL, ONE_R])

    broker.on_bar(BTC, fill_bar)
    broker.on_bar(BTC, one_r_bar)

    (exposure,) = broker.exposures()
    assert exposure.risk_amount == 0.0
    assert exposure.notional == pytest.approx(2_000.0)


def test_symbol_cannot_hold_two_orders_at_once() -> None:
    broker = make_broker()
    broker.submit(ticket(make_signal(), 20.0))

    with pytest.raises(ValueError, match="已經有部位或進場單"):
        broker.submit(ticket(make_signal(1.0), 20.0))


def test_cancelling_an_unknown_order_does_nothing() -> None:
    broker = make_broker()
    signal = make_signal()
    broker.submit(ticket(signal, 20.0))

    assert not broker.cancel(BTC, "other-setup", OrderOutcome.INVALIDATED)
    assert not broker.cancel(ETH, signal.setup.setup_id, OrderOutcome.INVALIDATED)
    assert broker.cancel(BTC, signal.setup.setup_id, OrderOutcome.INVALIDATED)
    assert broker.outcomes == {OrderOutcome.INVALIDATED.value: 1}


def test_funding_without_a_position_changes_nothing() -> None:
    broker = make_broker()

    broker.on_funding(BTC, 0.0001)

    assert broker.balance == 10_000.0
    assert broker.funding_settlements == 0
