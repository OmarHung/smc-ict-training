"""模擬交易帳戶在某一刻的樣子：餘額、權益、已實現與未實現損益、當日損益、曝險、風險狀態。

預設的情境（見 `tests/fixtures/backtests.py`）：帳戶 10,000、槓桿 5 倍，多單在 100 進場 20 張，
沒有交易成本。
"""

from collections.abc import Sequence
from datetime import date
from typing import Any

import pytest

from app.modules.backtesting.simulator import simulate_session
from app.modules.backtesting.types import Signal
from app.modules.paper_trading.account import account_snapshot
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
from tests.fixtures.sessions import M15

pytestmark = pytest.mark.unit

RALLY: Row = (101.5, 103.5, 101.0, 103.0)
BARS_PER_DAY = 96


def snapshot_of(
    rows: Sequence[Row],
    signals: Sequence[Signal] | None = None,
    *,
    is_final: bool = False,
    **changes: Any,
) -> dict[str, Any]:
    spec = make_spec(end=(BAR_START + len(rows) * M15.delta).isoformat(), **changes)
    used = [make_signal()] if signals is None else signals
    simulation = simulate_session(spec, {BTC: market(rows)}, used, is_final=is_final)
    return account_snapshot(simulation, spec)


def test_open_position_shows_up_as_unrealized_profit_and_used_margin() -> None:
    snapshot = snapshot_of([FILL, QUIET])

    assert snapshot["as_of"] == at(0.5)
    assert (snapshot["initial_equity"], snapshot["balance"]) == (10_000, 10_000)
    assert snapshot["equity"] == pytest.approx(10_030.0)
    assert (snapshot["unrealized_pnl"], snapshot["realized_pnl"]) == (pytest.approx(30.0), 0)
    assert snapshot["total_return_pct"] == pytest.approx(0.3)
    # 20 張 × 100 ÷ 5 倍槓桿
    assert snapshot["used_margin"] == pytest.approx(400.0)
    assert snapshot["available_margin"] == pytest.approx(9_630.0)
    assert (
        snapshot["open_positions"],
        snapshot["pending_orders"],
        snapshot["closed_positions"],
    ) == (1, 0, 0)


def test_closed_trade_moves_the_profit_from_unrealized_to_realized() -> None:
    snapshot = snapshot_of([FILL, TAKE_PROFIT, QUIET])

    assert (snapshot["balance"], snapshot["equity"]) == (pytest.approx(10_200.0),) * 2
    assert (snapshot["realized_pnl"], snapshot["unrealized_pnl"]) == (pytest.approx(200.0), 0)
    assert (snapshot["open_positions"], snapshot["closed_positions"]) == (0, 1)
    assert snapshot["used_margin"] == 0


def test_exposure_separates_what_is_held_from_what_is_still_only_an_order() -> None:
    held = snapshot_of([FILL, QUIET])["exposure"]
    waiting = snapshot_of([QUIET, QUIET])["exposure"]

    assert (held["open_notional"], held["pending_notional"]) == (pytest.approx(2_000.0), 0)
    assert (held["open_risk"], held["pending_risk"]) == (pytest.approx(100.0), 0)
    assert held["exposure_pct"] == pytest.approx(2_000 / 10_030 * 100)
    assert held["items"] == [
        {
            "symbol": BTC,
            "direction": "long",
            "notional": pytest.approx(2_000.0),
            "risk_amount": pytest.approx(100.0),
            "is_pending": False,
        }
    ]
    assert (waiting["open_notional"], waiting["pending_notional"]) == (0, pytest.approx(2_000.0))
    assert [item["is_pending"] for item in waiting["items"]] == [True]


def test_daily_profit_counts_from_the_first_equity_seen_that_utc_day() -> None:
    # 第 96 根在隔天 00:00 收盤：那一刻的權益（10,030）是隔天的起點
    rows = [FILL] + [QUIET] * (BARS_PER_DAY - 1) + [RALLY]

    snapshot = snapshot_of(rows, execution={"max_holding_bars": 400})

    assert snapshot["day"] == date(2026, 3, 3)
    assert snapshot["day_start_equity"] == pytest.approx(10_030.0)
    assert snapshot["equity"] == pytest.approx(10_060.0)
    assert snapshot["daily_pnl"] == pytest.approx(30.0)
    assert snapshot["daily_pnl_pct"] == pytest.approx(30 / 10_030 * 100)


def test_first_day_counts_from_the_initial_equity() -> None:
    snapshot = snapshot_of([FILL, QUIET])

    assert (snapshot["day"], snapshot["day_start_equity"]) == (date(2026, 3, 2), 10_000)
    assert snapshot["daily_pnl"] == pytest.approx(30.0)


def test_risk_state_reports_the_drawdown_and_what_is_blocking_new_entries() -> None:
    limits = {"max_consecutive_losses": 1, "consecutive_loss_cooldown_hours": 3}

    risk = snapshot_of([FILL, STOP_LOSS, QUIET], risk=limits)["risk"]

    assert risk["consecutive_losses"] == 1
    assert risk["peak_equity"] == pytest.approx(10_020.0)
    assert risk["drawdown_pct"] == pytest.approx((10_020 - 9_900) / 10_020 * 100)
    assert risk["daily_loss_pct"] == pytest.approx(1.0)
    assert risk["blocked_by"] == "consecutive_losses"
    assert "連續虧損 1 筆" in risk["blocked_detail"]
    assert risk["halted_at"] is None


def test_account_that_can_open_new_positions_is_not_blocked() -> None:
    risk = snapshot_of([FILL, QUIET])["risk"]

    assert (risk["blocked_by"], risk["blocked_detail"]) == (None, None)
    assert (risk["drawdown_pct"], risk["consecutive_losses"]) == (0, 0)


def test_stopped_session_has_nothing_open_and_no_exposure() -> None:
    snapshot = snapshot_of([FILL, QUIET], is_final=True)

    assert (snapshot["open_positions"], snapshot["pending_orders"]) == (0, 0)
    assert snapshot["equity"] == snapshot["balance"] == pytest.approx(10_030.0)
    assert snapshot["exposure"]["items"] == []
    assert snapshot["exposure"]["exposure_pct"] == 0
