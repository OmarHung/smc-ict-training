"""模擬交易的策略設定：回測設定去掉時間範圍。開始時間由系統決定，結束時間每次重算都不同。"""

from datetime import UTC, datetime
from typing import Any

import pytest

from app.modules.backtesting.config import BACKTEST_VERSION
from app.modules.backtesting.spec_io import spec_from_dict
from app.modules.paper_trading.strategy import (
    parse_strategy,
    session_spec,
    strategy_dict,
    strategy_fingerprint,
)

pytestmark = pytest.mark.unit

START = datetime(2026, 12, 26, 7, 40, tzinfo=UTC)
END = datetime(2026, 12, 26, 9, 5, tzinfo=UTC)
MODEL_A = "7b1f6c0e-58e1-4f0e-9a43-0f2f6d1f3a01"
MODEL_B = "7b1f6c0e-58e1-4f0e-9a43-0f2f6d1f3a02"


def strategy(**changes: Any) -> dict[str, Any]:
    return {
        "exchange": "okx",
        "symbols": ["BTC-USDT-SWAP"],
        "definitions": ["sweep_mss_fvg_15m"],
        **changes,
    }


def test_strategy_is_a_backtest_spec_without_a_time_range() -> None:
    stored = strategy_dict(parse_strategy(strategy(execution={"taker_fee_pct": 0.06})))

    assert "start" not in stored and "end" not in stored
    assert stored["versions"]["backtest"] == BACKTEST_VERSION
    assert stored["execution"]["taker_fee_pct"] == 0.06
    assert stored["account"]["initial_equity"] == 10_000


def test_session_spec_is_the_same_spec_a_backtest_of_that_range_would_use() -> None:
    stored = strategy_dict(parse_strategy(strategy(risk={"max_open_positions": 2})))

    spec = session_spec(stored, start=START, end=END)

    backtest = spec_from_dict(
        strategy(start=START.isoformat(), end=END.isoformat(), risk={"max_open_positions": 2})
    )
    assert spec == backtest
    assert (spec.start, spec.end) == (START, END)


@pytest.mark.parametrize("key", ["start", "end"])
def test_strategy_with_a_time_range_is_refused(key: str) -> None:
    with pytest.raises(ValueError, match="不包含 start 與 end"):
        parse_strategy(strategy(**{key: "2026-01-01T00:00:00Z"}))


def test_strategy_with_more_than_one_model_is_refused() -> None:
    filters = [{"model_id": MODEL_A, "threshold": 0.5}, {"model_id": MODEL_B, "threshold": 0.5}]

    with pytest.raises(ValueError, match="只能使用一個模型"):
        parse_strategy(strategy(ai_filters=filters))


def test_strategy_that_is_not_an_object_is_refused() -> None:
    with pytest.raises(ValueError, match="必須是物件"):
        parse_strategy(["okx"])  # type: ignore[arg-type]


def test_unknown_field_is_refused_like_in_a_backtest() -> None:
    with pytest.raises(ValueError, match="未知的欄位"):
        parse_strategy(strategy(leverage=10))


def test_fingerprint_identifies_the_settings_not_the_time() -> None:
    first = parse_strategy(strategy())
    again = parse_strategy(strategy())
    different = parse_strategy(strategy(execution={"taker_fee_pct": 0.06}))

    assert strategy_fingerprint(first) == strategy_fingerprint(again)
    assert strategy_fingerprint(first) == strategy_fingerprint(
        session_spec(strategy_dict(first), start=START, end=END)
    )
    assert strategy_fingerprint(first) != strategy_fingerprint(different)


def test_strategy_stored_by_another_engine_version_cannot_be_resumed() -> None:
    stored = strategy_dict(parse_strategy(strategy()))
    stale = {**stored, "versions": {**stored["versions"], "backtest": "0.9.0"}}

    with pytest.raises(ValueError, match="版本不符"):
        session_spec(stale, start=START, end=END)
