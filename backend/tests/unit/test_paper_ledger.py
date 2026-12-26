"""模擬交易的帳本：把一次模擬攤成訊號、進場單、部位、交易明細與權益的列。

帳本要做到兩件事：

- 每一列都追溯得到「為什麼」：決策的每一項檢查、當時的價位與張數、每一次成交的成本。
- 重算之後，已經發生的部分一模一樣（同一個雜湊）；只有新的時刻之後的列需要寫入。

情境見 `tests/fixtures/backtests.py`（手寫的）與 `tests/fixtures/sessions.py`（隨機的）。
"""

from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime
from typing import Any

import pytest

from app.modules.backtesting.simulator import simulate_session
from app.modules.backtesting.types import Signal
from app.modules.paper_trading.ledger import SESSION_END, Ledger, build_ledger
from app.modules.setups.types import SetupStatus
from tests.fixtures.backtests import (
    BTC,
    FILL,
    QUIET,
    STOP_LOSS,
    TAKE_PROFIT,
    Row,
    at,
    make_signal,
    make_spec,
    market,
)
from tests.fixtures.bars import BAR_START
from tests.fixtures.sessions import (
    BAR_COUNT,
    CONTRACTS,
    COSTS,
    CUTS,
    M15,
    SEEDS,
    scenario,
    session_at,
    spec_at,
)

pytestmark = pytest.mark.unit

SETUP_ID = make_signal().setup.setup_id
INITIAL_EQUITY = 10_000.0


def ledger_of(
    rows: Sequence[Row],
    signals: Sequence[Signal] | None = None,
    *,
    is_final: bool = False,
    funding: Sequence[tuple[datetime, float]] = (),
    **changes: Any,
) -> Ledger:
    spec = make_spec(end=(BAR_START + len(rows) * M15.delta).isoformat(), **changes)
    markets = {BTC: market(rows, funding=tuple(funding))}
    used = [make_signal()] if signals is None else signals
    simulation = simulate_session(spec, markets, used, is_final=is_final)
    return build_ledger(simulation, spec, CONTRACTS)


def random_ledger(seed: int, cut: int, *, is_final: bool = False) -> Ledger:
    bars, signals = scenario(seed)
    simulation = session_at(bars, signals, cut, is_final=is_final)
    return build_ledger(simulation, spec_at(bars, cut), CONTRACTS)


# ---- 訊號：每一個送進決策引擎的 Setup ----
def test_approved_setup_is_recorded_with_the_decision_and_the_size_behind_it() -> None:
    ledger = ledger_of([FILL, QUIET])

    (signal,) = ledger.signals
    assert (signal["setup_id"], signal["symbol"], signal["direction"]) == (SETUP_ID, BTC, "long")
    assert (signal["detected_at"], signal["action"], signal["reason"]) == (at(0), "buy", None)
    assert (signal["entry_price"], signal["stop_loss"], signal["take_profit"]) == (100, 95, 110)
    assert (signal["contracts"], signal["risk_amount"]) == (20, pytest.approx(100.0))
    assert signal["checks"][0] == {
        "name": "setup_rules",
        "passed": True,
        "detail": "規則引擎認定這個 Setup 成立",
    }
    assert all(check["passed"] for check in signal["checks"])
    assert [check["name"] for check in signal["risk_checks"]]


def test_setup_the_rules_rejected_is_recorded_with_the_reason_and_no_size() -> None:
    refused = make_signal(status=SetupStatus.REJECTED)

    ledger = ledger_of([QUIET, QUIET], [refused])

    (signal,) = ledger.signals
    assert (signal["action"], signal["reason"], signal["setup_status"]) == (
        "reject",
        "setup_rules",
        "rejected",
    )
    assert (signal["contracts"], signal["risk_amount"], signal["risk_checks"]) == (None, None, [])
    assert signal["checks"][-1]["passed"] is False
    assert ledger.orders == ()


def test_signal_keeps_the_setup_as_it_was_known_at_detection() -> None:
    ledger = ledger_of([FILL, QUIET])

    setup = ledger.signals[0]["setup"]
    assert setup["conditions"] == {"htf_bias_aligned": True, "stop_too_wide": False}
    assert "invalidated_at" not in setup and "invalidation_reason" not in setup
    assert (ledger.signals[0]["sessions"], ledger.signals[0]["trend"]) == (["london"], "bull_trend")
    assert ledger.signals[0]["score"] is None


# ---- 進場單 ----
def test_order_waiting_to_fill_is_pending() -> None:
    ledger = ledger_of([QUIET, QUIET])

    (order,) = ledger.orders
    assert (order["setup_id"], order["order_type"], order["price"]) == (SETUP_ID, "limit", 100)
    assert (order["status"], order["submitted_at"], order["closed_at"]) == ("pending", at(0), None)
    assert (order["contracts"], order["deadline"]) == (20, at(5))


def test_order_is_closed_with_its_outcome_at_the_moment_it_happened() -> None:
    filled, expired = make_signal(), make_signal(6.0)

    ledger = ledger_of([FILL, TAKE_PROFIT] + [QUIET] * 46, [filled, expired])

    assert [(order["status"], order["closed_at"]) for order in ledger.orders] == [
        ("filled", at(0.25)),
        ("expired", at(11.0)),
    ]


# ---- 部位 ----
def test_open_position_is_marked_to_the_last_close() -> None:
    ledger = ledger_of([FILL, QUIET])

    (position,) = ledger.positions
    assert (position["status"], position["sequence"]) == ("open", None)
    assert (position["entry_time"], position["entry_price"]) == (at(0.25), 100)
    assert (position["contracts"], position["initial_contracts"]) == (20, 20)
    assert (position["mark_price"], position["unrealized_pnl"]) == (101.5, pytest.approx(30.0))
    assert (position["exit_time"], position["net_pnl"], position["exit_reason"]) == (
        None,
        None,
        None,
    )
    assert [fill["kind"] for fill in position["fills"]] == ["entry"]


def test_closed_position_carries_its_result_and_no_mark() -> None:
    ledger = ledger_of([FILL, TAKE_PROFIT, QUIET])

    (position,) = ledger.positions
    assert (position["status"], position["sequence"], position["contracts"]) == ("closed", 1, 0)
    assert (position["exit_time"], position["exit_price"]) == (at(0.5), 110)
    assert (position["net_pnl"], position["r_net"]) == (pytest.approx(200.0), pytest.approx(2.0))
    assert position["exit_reason"] == "take_profit"
    assert (position["mark_price"], position["unrealized_pnl"]) == (None, None)


def test_position_closed_by_stopping_the_session_says_so() -> None:
    ledger = ledger_of([FILL, QUIET], is_final=True)

    (position,) = ledger.positions
    assert (position["status"], position["exit_reason"]) == ("closed", SESSION_END)
    assert ledger.transactions[-1]["kind"] == SESSION_END


def test_order_cancelled_by_stopping_the_session_says_so() -> None:
    ledger = ledger_of([QUIET, QUIET], is_final=True)

    assert [(order["status"], order["closed_at"]) for order in ledger.orders] == [
        (SESSION_END, at(0.5))
    ]


# ---- 交易明細：每一筆讓餘額改變的事 ----
def test_each_fill_and_each_funding_settlement_is_a_transaction_in_time_order() -> None:
    rows = [FILL, QUIET, QUIET, QUIET, STOP_LOSS]
    costs = {**COSTS, "max_holding_bars": 96}

    ledger = ledger_of(rows, execution=costs, funding=[(at(0.75), 0.001)])

    assert [(item["sequence"], item["time"], item["kind"]) for item in ledger.transactions] == [
        (1, at(0.25), "entry"),
        (2, at(0.75), "funding"),
        (3, at(1.25), "stop_loss"),
    ]
    entry, funding, stop = ledger.transactions
    contracts = entry["contracts"]
    # 進場只付手續費；資金費率是多單支付（名目價值 × 費率）；出場是價差減手續費
    assert entry["amount"] == pytest.approx(-entry["fee"]) and entry["fee"] > 0
    assert (funding["rate"], funding["price"], funding["fee"]) == (0.001, None, 0)
    assert funding["amount"] == pytest.approx(-contracts * 101.5 * 0.001)
    assert (stop["reference_price"], stop["is_taker"]) == (95, True)
    assert stop["price"] < 95
    assert stop["amount"] == pytest.approx((stop["price"] - 100) * contracts - stop["fee"])


@pytest.mark.parametrize("seed", SEEDS)
@pytest.mark.parametrize("is_final", [False, True])
def test_transactions_add_up_to_the_change_in_balance(seed: int, is_final: bool) -> None:
    bars, signals = scenario(seed)
    simulation = session_at(bars, signals, BAR_COUNT, is_final=is_final)

    ledger = build_ledger(simulation, spec_at(bars, BAR_COUNT), CONTRACTS)

    assert len(ledger.transactions) > 10
    total = sum(item["amount"] for item in ledger.transactions)
    assert INITIAL_EQUITY + total == pytest.approx(simulation.balance)
    assert [item["sequence"] for item in ledger.transactions] == list(
        range(1, len(ledger.transactions) + 1)
    )
    moments = [item["time"] for item in ledger.transactions]
    assert moments == sorted(moments)


def test_equity_has_one_row_per_moment_ending_at_the_current_equity() -> None:
    ledger = ledger_of([FILL, QUIET])

    assert [(row["time"], row["balance"], row["equity"]) for row in ledger.equity] == [
        (at(0.25), 10_000, pytest.approx(10_020.0)),
        (at(0.5), 10_000, pytest.approx(10_030.0)),
    ]


# ---- 重算：過去不變 ----
@pytest.mark.parametrize("seed", SEEDS)
def test_history_checksum_of_an_earlier_moment_is_the_same_after_more_bars(seed: int) -> None:
    full = random_ledger(seed, BAR_COUNT)

    for cut in CUTS:
        earlier = random_ledger(seed, cut)

        assert full.checksum(until=earlier.as_of) == earlier.checksum()
        assert full.checksum() != earlier.checksum()


def test_history_checksum_changes_when_the_past_is_different() -> None:
    bars, signals = scenario(0)
    recorded = build_ledger(session_at(bars, signals, 150), spec_at(bars, 150), CONTRACTS)
    filled = recorded.transactions[0]["setup_id"]
    without = [signal for signal in signals if signal.setup.setup_id != filled]

    replayed = build_ledger(session_at(bars, without, 150), spec_at(bars, 150), CONTRACTS)

    assert replayed.checksum() != recorded.checksum()


def test_history_checksum_changes_when_a_past_price_is_revised() -> None:
    bars, signals = scenario(0)
    recorded = build_ledger(session_at(bars, signals, 150), spec_at(bars, 150), CONTRACTS)
    # 找一個持有部位的時刻：那一根的收盤價改了，當時的權益就不一樣
    held = next(row["time"] for row in recorded.equity if row["equity"] != row["balance"])
    index = next(i for i, bar in enumerate(bars) if bar.close_time == held)
    bar = bars[index]
    revised = [*bars]
    revised[index] = replace(bar, close=bar.high if bar.close != bar.high else bar.low)

    replayed = build_ledger(session_at(revised, signals, 150), spec_at(revised, 150), CONTRACTS)

    assert replayed.checksum() != recorded.checksum()


def _stored_after(earlier: Ledger, later: Ledger) -> dict[str, list[dict[str, Any]]]:
    """照資料庫的做法，把 `later` 裡從 `earlier.as_of` 起有變動的列寫進 `earlier` 的內容。"""
    since = earlier.as_of
    delta = later.changed_since(since)
    stored: dict[str, list[dict[str, Any]]] = {}
    for table in ("signals", "orders", "positions"):
        rows = {row["setup_id"]: row for row in getattr(earlier, table)}
        rows.update({row["setup_id"]: row for row in getattr(delta, table)})
        stored[table] = list(rows.values())
    for table in ("transactions", "equity"):
        kept = [row for row in getattr(earlier, table) if row["time"] < since]
        stored[table] = [*kept, *getattr(delta, table)]
    return stored


def _by_setup(rows: Sequence[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {row["setup_id"]: row for row in rows}


@pytest.mark.parametrize("seed", SEEDS)
@pytest.mark.parametrize("is_final", [False, True])
def test_writing_only_what_changed_since_the_last_time_gives_the_full_ledger(
    seed: int, is_final: bool
) -> None:
    for cut, following in zip(CUTS, (*CUTS[1:], BAR_COUNT), strict=True):
        earlier = random_ledger(seed, cut)
        # 停止時是在同一個時刻再算一次（把部位平倉、進場單取消）
        later = random_ledger(seed, cut if is_final else following, is_final=is_final)

        stored = _stored_after(earlier, later)

        for table in ("signals", "orders", "positions"):
            assert _by_setup(stored[table]) == _by_setup(getattr(later, table)), table
        assert stored["transactions"] == list(later.transactions)
        assert stored["equity"] == list(later.equity)


def test_nothing_before_the_given_moment_is_written_again() -> None:
    earlier, later = random_ledger(1, 97), random_ledger(1, 211)

    delta = later.changed_since(earlier.as_of)

    assert 0 < len(delta.signals) < len(later.signals)
    assert all(row["detected_at"] >= earlier.as_of for row in delta.signals)
    assert all(row["time"] >= earlier.as_of for row in (*delta.transactions, *delta.equity))
    untouched = {row["setup_id"] for row in later.positions} - {
        row["setup_id"] for row in delta.positions
    }
    assert untouched, "之前就已經出場的部位不應該重寫"
    assert all(
        _by_setup(later.positions)[setup_id]["exit_time"] < earlier.as_of for setup_id in untouched
    )


def test_everything_is_written_the_first_time() -> None:
    ledger = random_ledger(2, 150)

    assert ledger.changed_since(None) == ledger
