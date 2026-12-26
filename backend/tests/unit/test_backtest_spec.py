"""回測設定：檢查、正規化、往返（to_dict → spec_from_dict）與識別碼。"""

from typing import Any

import pytest

from app.core.timeframes import Timeframe
from app.modules.backtesting.config import (
    BACKTEST_VERSION,
    AiFilter,
    BacktestSpec,
    BreakEven,
    EntryOrderType,
    ExecutionConfig,
    ManagementConfig,
    PartialTarget,
    TrailingStop,
)
from app.modules.backtesting.spec_io import spec_from_dict
from app.modules.risk_management.sizing import SizingMethod

pytestmark = pytest.mark.unit

BTC, ETH = "BTC-USDT-SWAP", "ETH-USDT-SWAP"
DEFINITION = "sweep_mss_fvg_15m"
MODEL_ID = "d410204f-dd83-442c-8342-7fa2695d6a66"


def payload(**changes: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "exchange": "okx",
        "symbols": [ETH, BTC],
        "start": "2026-03-01T00:00:00Z",
        "end": "2026-06-01T00:00:00Z",
        "definitions": [DEFINITION],
    }
    return {**base, **changes}


def load(**changes: Any) -> BacktestSpec:
    return spec_from_dict(payload(**changes))


# ---- 預設值與正規化 ----
def test_minimal_payload_uses_documented_defaults() -> None:
    spec = load()

    assert spec.symbols == (BTC, ETH)
    assert spec.warmup_days == 90
    assert spec.execution == ExecutionConfig()
    assert spec.execution.timeframe is Timeframe.M5
    assert spec.execution.entry_order is EntryOrderType.LIMIT
    assert spec.management == ManagementConfig()
    assert spec.account.initial_equity == 10_000.0
    assert spec.account.sizing.method is SizingMethod.FIXED_FRACTIONAL
    assert spec.ai_filters == ()


def test_builtin_definition_is_expanded_and_rule_configs_completed() -> None:
    spec = load()

    assert [definition.name for definition in spec.definitions] == [DEFINITION]
    assert Timeframe.M15 in spec.engine_timeframes
    assert spec.trigger_timeframes == (Timeframe.M15,)


def test_data_timeframes_cover_engine_regime_and_execution() -> None:
    spec = load()

    assert set(spec.data_timeframes) >= {Timeframe.M5, Timeframe.M15, Timeframe.H4}
    assert list(spec.data_timeframes) == sorted(spec.data_timeframes, key=lambda tf: tf.seconds)


def test_every_section_can_be_overridden() -> None:
    spec = load(
        warmup_days=30,
        execution={
            "timeframe": "15m",
            "entry_order": "market",
            "taker_fee_pct": 0.06,
            "slippage_pct": 0.05,
            "max_participation_pct": 5,
            "apply_funding": False,
        },
        management={
            "partial_targets": [{"r_multiple": 1, "fraction": 0.5}],
            "break_even": {"trigger_r": 1},
            "trailing_stop": {"activation_r": 1.5, "distance_r": 1},
        },
        account={
            "initial_equity": 50_000,
            "leverage": 2,
            "sizing": {"method": "fixed_risk", "risk_amount": 250},
        },
        risk={"max_daily_loss_pct": None, "correlation_groups": [[BTC, ETH]]},
        decision={"min_risk_reward": 1.5, "filters": {"sessions": ["london"]}},
        ai_filters=[{"model_id": MODEL_ID, "threshold": 0.4}],
    )

    assert spec.warmup_days == 30
    assert spec.execution.timeframe is Timeframe.M15
    assert spec.execution.entry_order is EntryOrderType.MARKET
    assert spec.execution.max_participation_pct == 5
    assert not spec.execution.apply_funding
    assert spec.management.partial_targets == (PartialTarget(1, 0.5),)
    assert spec.management.break_even == BreakEven(1)
    assert spec.management.trailing_stop == TrailingStop(1.5, 1)
    assert spec.account.sizing.risk_amount == 250
    assert spec.risk.max_daily_loss_pct is None
    assert spec.risk.correlation_groups == ((BTC, ETH),)
    assert spec.decision.filters.sessions == ("london",)
    assert spec.ai_filters == (AiFilter(MODEL_ID, 0.4),)


# ---- 往返與識別碼 ----
def test_spec_survives_a_round_trip_through_json() -> None:
    spec = load(
        management={"partial_targets": [{"r_multiple": 1, "fraction": 0.5}]},
        ai_filters=[{"model_id": MODEL_ID, "threshold": 0.4}],
    )

    restored = spec_from_dict(spec.to_dict())

    assert restored == spec
    assert restored.fingerprint() == spec.fingerprint()


def test_stored_spec_records_the_engine_versions() -> None:
    assert load().to_dict()["versions"]["backtest"] == BACKTEST_VERSION


def test_fingerprint_ignores_the_order_of_symbols() -> None:
    assert load(symbols=[BTC, ETH]).fingerprint() == load(symbols=[ETH, BTC]).fingerprint()


@pytest.mark.parametrize(
    "changes",
    [
        {"end": "2026-06-02T00:00:00Z"},
        {"execution": {"slippage_pct": 0.03}},
        {"account": {"leverage": 2}},
        {"risk": {"max_open_positions": 2}},
        {"decision": {"min_risk_reward": 2}},
        {"management": {"break_even": {"trigger_r": 1}}},
        {"ai_filters": [{"model_id": MODEL_ID, "threshold": 0.5}]},
    ],
)
def test_fingerprint_changes_with_anything_that_affects_the_result(
    changes: dict[str, Any],
) -> None:
    assert load(**changes).fingerprint() != load().fingerprint()


def test_spec_saved_by_another_engine_version_is_refused() -> None:
    stored = load().to_dict()
    stored["versions"] = {**stored["versions"], "backtest": "0.9.0"}

    with pytest.raises(ValueError, match="版本不符"):
        spec_from_dict(stored)


# ---- 拒絕 ----
@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"unknown": 1}, "未知的欄位"),
        ({"execution": {"speed": "fast"}}, "未知的設定"),
        ({"account": {"sizing": {"kelly": 0.5}}}, "未知的設定"),
        ({"symbols": []}, "symbols"),
        ({"definitions": ["no_such_setup"]}, "沒有名為"),
        ({"start": "2026-03-01"}, "start"),
        ({"end": "2026-02-01T00:00:00Z"}, "end 必須晚於 start"),
        ({"execution": {"timeframe": "1H"}}, "execution.timeframe"),
        ({"execution": {"timeframe": "2m"}}, "execution"),
        ({"execution": {"taker_fee_pct": -0.1}}, "taker_fee_pct"),
        ({"execution": {"taker_fee_pct": "0.05"}}, "execution"),
        ({"execution": {"fill_rule": "maybe"}}, "execution"),
        ({"execution": {"max_participation_pct": 0}}, "max_participation_pct"),
        ({"execution": {"max_holding_bars": 0}}, "max_holding_bars"),
        ({"execution": {"stop_entry_offset_r": 0}}, "stop_entry_offset_r"),
        ({"account": {"initial_equity": 0}}, "initial_equity"),
        ({"account": {"leverage": 10}}, "risk.max_leverage"),
        ({"risk": {"max_drawdown_pct": 0}}, "max_drawdown_pct"),
        ({"decision": {"filters": {"sessions": ["mars"]}}}, "filters.sessions"),
        ({"ai_filters": [{"model_id": "not-a-uuid", "threshold": 0.5}]}, "model_id"),
        ({"ai_filters": [{"model_id": MODEL_ID}]}, "ai_filters"),
        ({"ai_filters": {"model_id": MODEL_ID, "threshold": 0.5}}, "ai_filters 必須是清單"),
        (
            {"ai_filters": [{"model_id": MODEL_ID, "threshold": 0.5}] * 2},
            "model_id 不可重複",
        ),
    ],
)
def test_bad_input_is_refused_with_a_message(changes: dict[str, Any], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        load(**changes)


def test_missing_required_fields_are_listed() -> None:
    with pytest.raises(ValueError, match="缺少必要的欄位：symbols"):
        spec_from_dict({key: value for key, value in payload().items() if key != "symbols"})


def test_too_many_ai_filters_are_refused() -> None:
    filters = [
        {"model_id": f"00000000-0000-0000-0000-00000000000{n}", "threshold": 0.5} for n in range(5)
    ]

    with pytest.raises(ValueError, match="ai_filters 最多 4 個"):
        load(ai_filters=filters)


# ---- 部位管理的檢查 ----
@pytest.mark.parametrize(
    "targets",
    [
        [{"r_multiple": 1, "fraction": 0.6}, {"r_multiple": 2, "fraction": 0.4}],
        [{"r_multiple": 2, "fraction": 0.3}, {"r_multiple": 1, "fraction": 0.3}],
        [{"r_multiple": 0, "fraction": 0.3}],
        [{"r_multiple": 1, "fraction": 0}],
        [{"r_multiple": 1, "fraction": 1}],
        [{"r_multiple": n + 1, "fraction": 0.1} for n in range(5)],
    ],
)
def test_partial_targets_must_be_ordered_and_leave_a_remainder(
    targets: list[dict[str, float]],
) -> None:
    with pytest.raises(ValueError, match="partial_targets"):
        load(management={"partial_targets": targets})


@pytest.mark.parametrize(
    "rule", [{"trigger_r": 0}, {"trigger_r": 1, "offset_r": 1}, {"trigger_r": 1, "offset_r": -0.1}]
)
def test_break_even_must_move_the_stop_to_a_price_already_passed(rule: dict[str, float]) -> None:
    with pytest.raises(ValueError, match="break_even"):
        load(management={"break_even": rule})


@pytest.mark.parametrize(
    "rule", [{"activation_r": -1, "distance_r": 1}, {"activation_r": 1, "distance_r": 0}]
)
def test_trailing_stop_needs_a_positive_distance(rule: dict[str, float]) -> None:
    with pytest.raises(ValueError, match="trailing_stop"):
        load(management={"trailing_stop": rule})


def test_taker_slip_is_slippage_plus_half_the_spread() -> None:
    execution = ExecutionConfig(slippage_pct=0.02, spread_pct=0.01)

    assert execution.taker_slip == pytest.approx(0.00025)
