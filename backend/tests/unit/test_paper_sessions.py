"""開始模擬交易之前的檢查：到期限那一刻，一次重算要讀取的 K 線不能超過上限。

每一次處理都從帳戶開始的那一刻重算，要讀取的 K 線隨時間變多。開始時就超過上限的設定，
跑到一半一定會每一次都失敗——所以在開始之前就拒絕。
"""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.modules.backtesting.config import BacktestSpec
from app.modules.paper_trading.strategy import session_spec
from app.services.paper_sessions import bar_budget_problem, projected_bars

pytestmark = pytest.mark.unit

START = datetime(2026, 12, 26, 7, 40, tzinfo=UTC)
DAY = timedelta(days=1)


def spec(*, days: int, **changes: Any) -> BacktestSpec:
    strategy = {
        "exchange": "okx",
        "symbols": ["BTC-USDT-SWAP"],
        "definitions": ["sweep_mss_fvg_15m"],
        **changes,
    }
    return session_spec(strategy, start=START, end=START + days * DAY)


def test_projection_counts_the_warmup_and_the_whole_session_for_every_series() -> None:
    planned = spec(days=30)
    warmed = {*planned.engine_timeframes, planned.regime.timeframe}

    expected = sum(
        ((30 + planned.warmup_days) if timeframe in warmed else 30) * DAY // timeframe.delta
        for timeframe in planned.data_timeframes
    )

    assert projected_bars(planned) == expected


def test_projection_grows_with_the_symbols_and_the_length_of_the_session() -> None:
    one = projected_bars(spec(days=30))

    assert projected_bars(spec(days=30, symbols=["BTC-USDT-SWAP", "ETH-USDT-SWAP"])) == 2 * one
    assert projected_bars(spec(days=90)) > one


def test_session_that_fits_the_limit_has_no_problem() -> None:
    planned = spec(days=30)

    assert bar_budget_problem(planned, max_bars=projected_bars(planned)) is None


def test_session_that_would_outgrow_the_limit_is_refused_with_the_numbers() -> None:
    planned = spec(days=30)
    needed = projected_bars(planned)

    problem = bar_budget_problem(planned, max_bars=needed - 1)

    assert problem is not None
    assert str(needed) in problem and str(needed - 1) in problem
    assert "max_days" in problem
