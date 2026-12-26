"""Tool Gateway：權限、參數檢查、預算、稽核，以及每個工具的內容。"""

import json
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any

import pytest

from app.modules.backtesting.config import EntryOrderType, ExecutionConfig
from app.modules.backtesting.types import Signal
from app.modules.knowledge.index import KnowledgeIndex
from app.modules.tool_gateway.catalog import ROLE_TOOLS, build_gateway, entry_plan_id
from app.modules.tool_gateway.economics import CostRates, cost_rates, trade_economics
from app.modules.tool_gateway.gateway import ToolGateway
from app.modules.tool_gateway.snapshot import BARS_KEPT
from app.modules.tool_gateway.types import ToolBudget, ToolStatus
from tests.fixtures.agents import RUN_ID, make_context
from tests.fixtures.dataset_db import BTC, ETH

SINGLE = "single_agent"


def gateway(budget: ToolBudget | None = None, **changes: Any) -> ToolGateway:
    return build_gateway(make_context(**changes), run_id=RUN_ID, budget=budget)


def ok(result: Any) -> dict[str, Any]:
    assert result.status is ToolStatus.OK, result.error
    return result.data


def code(result: Any) -> tuple[ToolStatus, str]:
    assert result.data is None
    return result.status, result.error["code"]


# ---- 權限 ----
def test_every_role_only_sees_its_own_tools() -> None:
    made = gateway()
    for role, allowed in ROLE_TOOLS.items():
        assert {spec.name for spec in made.specs(role)} == allowed
    assert made.specs("nobody") == ()


def test_forbidden_and_unknown_tools_look_the_same() -> None:
    made = gateway()
    forbidden = made.call("liquidity", "risk_preview", {})
    unknown = made.call("liquidity", "submit_live_order", {"side": "buy"})
    assert code(forbidden) == code(unknown) == (ToolStatus.FORBIDDEN, "tool_not_allowed")
    assert [item.tool for item in made.records] == ["risk_preview", "submit_live_order"]


def test_no_tool_has_side_effects() -> None:
    names = {name for allowed in ROLE_TOOLS.values() for name in allowed}
    assert all(name.startswith(("get_", "search_", "predict_", "risk_")) for name in names)


# ---- 參數 ----
@pytest.mark.parametrize(
    "arguments",
    [
        None,
        "x",
        {},
        {"instrument": BTC, "timeframes": ["15m"], "lookback_bars": 0},
        {"instrument": BTC, "timeframes": ["15m"], "lookback_bars": 10_000},
        {"instrument": BTC, "timeframes": ["15m"], "lookback_bars": "5"},
        {
            "instrument": BTC,
            "timeframes": ["15m"],
            "lookback_bars": 5,
            "as_of": "2030-01-01T00:00:00Z",
        },
    ],
)
def test_malformed_arguments_are_rejected(arguments: Any) -> None:
    result = gateway().call(SINGLE, "get_market_snapshot", arguments)
    assert code(result) == (ToolStatus.INVALID, "invalid_arguments")


def test_other_instruments_and_missing_timeframes_are_refused() -> None:
    made = gateway()
    base = {"timeframes": ["15m"], "lookback_bars": 1}
    other = made.call(SINGLE, "get_market_snapshot", {**base, "instrument": ETH})
    assert code(other) == (ToolStatus.FORBIDDEN, "instrument_not_in_run")
    missing = made.call(
        SINGLE, "get_market_snapshot", {**base, "instrument": BTC, "timeframes": ["1D"]}
    )
    assert code(missing) == (ToolStatus.MISSING, "timeframe_missing")


# ---- 預算與稽核 ----
def test_budgets_apply_per_agent_and_per_run() -> None:
    made = gateway(ToolBudget(per_agent=2, per_run=3))
    results = [made.call(role, "get_risk_policy", {}) for role in ("risk", "risk", "risk")]
    assert [item.status for item in results[:2]] == [ToolStatus.OK] * 2
    assert code(results[2]) == (ToolStatus.BUDGET_EXCEEDED, "budget_exceeded")
    assert code(made.call(SINGLE, "get_risk_policy", {}))[1] == "budget_exceeded"
    assert len(made.records) == 4


def test_every_call_is_recorded_even_when_it_fails() -> None:
    made = gateway()
    made.call("risk", "get_risk_policy", {})
    made.call("risk", "x" * 500, {"blob": "y" * 100_000})
    first, second = made.records
    assert (first.sequence, second.sequence) == (1, 2)
    assert first.result.is_ok
    assert len(second.tool) <= 64
    assert "truncated" in second.arguments
    assert made.evidence == {first.result.result_id}


def test_internal_errors_do_not_leak() -> None:
    @dataclass
    class Broken:
        model_id: str = "m"
        name: str = "模型"
        task: str = "classification"
        out_of_sample_from: datetime | None = datetime.min

        def predict(self, signal: Signal) -> float:
            raise RuntimeError("/secret/path")

    context = make_context()
    broken = Broken(out_of_sample_from=context.as_of - timedelta(days=1))
    made = build_gateway(replace(context, predictors={"m": broken}), run_id=RUN_ID)
    arguments = {"setup_id": context.signal.setup.setup_id, "registered_model_id": "m"}
    result = made.call(SINGLE, "predict_setup", arguments)
    assert code(result) == (ToolStatus.ERROR, "internal_error")
    assert "secret" not in result.to_json()


# ---- 內容 ----
def test_results_do_not_depend_on_which_role_asks() -> None:
    arguments = {"instrument": BTC, "timeframes": ["15m", "1H"], "lookback_bars": 3}
    assert ok(gateway().call("critic", "get_market_snapshot", arguments)) == ok(
        gateway().call(SINGLE, "get_market_snapshot", arguments)
    )


def test_structure_and_liquidity_can_be_cited() -> None:
    made = gateway()
    structure = made.call(
        SINGLE,
        "get_structure_events",
        {"instrument": BTC, "timeframe": "15m", "event_types": ["bos", "swing"], "limit": 5},
    )
    events = ok(structure)["events"]
    assert 0 < len(events) <= 5
    assert {item["type"] for item in events} <= {"bos", "swing"}
    assert {item["event_id"] for item in events} <= made.evidence

    levels = ok(
        made.call(
            SINGLE,
            "get_liquidity_events",
            {"instrument": BTC, "timeframe": "15m", "states": ["intact"], "limit": 20},
        )
    )["levels"]
    assert {item["side"] for item in levels} == {"BSL", "SSL"}
    assert all(item["state"] == "intact" for item in levels)


def test_the_candidate_is_listed_first_with_its_entry_plan() -> None:
    context = make_context()
    made = build_gateway(context, run_id=RUN_ID)
    arguments = {"instrument": BTC, "states": ["valid"], "limit": 10}
    setups = ok(made.call(SINGLE, "get_setups", arguments))["setups"]
    setup = context.signal.setup
    assert setups[0]["setup_id"] == setup.setup_id
    assert setups[0]["entry_plan"]["entry_plan_id"] == entry_plan_id(setup.setup_id)
    assert setups[0]["entry_plan"]["stop_loss"] == pytest.approx(setup.stop_loss, abs=0.01)


def test_definitions_features_and_policy() -> None:
    context = make_context()
    made = build_gateway(context, run_id=RUN_ID)
    setup = context.signal.setup
    found = ok(made.call(SINGLE, "get_setup_definitions", {"strategy_ids": [setup.definition]}))
    assert found["definitions"][0]["version"] == setup.definition_version
    unknown = made.call(SINGLE, "get_setup_definitions", {"strategy_ids": ["secret_strategy"]})
    assert code(unknown)[1] == "definition_not_found"
    features = ok(made.call("quantitative", "get_feature_snapshot", {"setup_id": setup.setup_id}))
    assert features["features"] == dict(context.signal.features or {})
    policy = ok(made.call(SINGLE, "get_risk_policy", {}))
    assert policy["limits"] == context.spec.risk.to_dict()


def test_risk_preview_is_the_engine_decision_and_only_covers_the_candidate() -> None:
    context = make_context()
    made = build_gateway(context, run_id=RUN_ID)
    setup_id = context.signal.setup.setup_id
    decision = context.preview()
    preview = ok(
        made.call(
            "risk",
            "risk_preview",
            {"setup_id": setup_id, "entry_plan_id": entry_plan_id(setup_id)},
        )
    )
    assert preview["is_eligible"] is True
    assert decision.size is not None
    assert preview["quantity"] == decision.size.contracts
    other = {"setup_id": setup_id, "entry_plan_id": "plan-my-own-prices"}
    assert code(made.call("risk", "risk_preview", other))[1] == "plan_not_found"


def test_empty_knowledge_is_not_evidence_against() -> None:
    made = gateway(knowledge=KnowledgeIndex(()))
    result = made.call(SINGLE, "search_knowledge", {"query": "sweep", "top_k": 3})
    assert ok(result)["chunks"] == []
    assert any("證據不足" in item for item in result.limitations)


@dataclass
class Model:
    out_of_sample_from: datetime | None
    task: str = "classification"
    model_id: str = "m"
    name: str = "模型 v1"

    def predict(self, signal: Signal) -> float | None:
        return 0.6


def test_models_that_saw_the_future_cannot_be_used() -> None:
    context = make_context()
    arguments = {"setup_id": context.signal.setup.setup_id, "registered_model_id": "m"}

    def ask(cutoff: datetime | None, task: str = "classification") -> Any:
        predictors = {"m": Model(cutoff, task)}
        made = build_gateway(replace(context, predictors=predictors), run_id=RUN_ID)
        return made.call(SINGLE, "predict_setup", arguments)

    for cutoff in (None, context.as_of + timedelta(seconds=1)):
        assert code(ask(cutoff)) == (ToolStatus.FORBIDDEN, "model_saw_the_future")
    data = ok(ask(context.as_of))
    assert (data["tp_probability_given_fill"], data["expected_net_r"]) == (0.6, None)
    data = ok(ask(context.as_of, "regression"))
    assert (data["tp_probability_given_fill"], data["expected_net_r"]) == (None, 0.6)
    unknown = build_gateway(context, run_id=RUN_ID).call(SINGLE, "predict_setup", arguments)
    assert code(unknown)[1] == "model_not_found"


def test_every_role_keeps_its_own_calls_whatever_the_earlier_roles_used() -> None:
    """前面的角色全部用完次數時，最後的風險與決策仍然要能取得 risk_preview。"""
    made = gateway()
    roles = [role for role in ROLE_TOOLS if role != SINGLE]
    for role in roles:
        assert made.remaining(role) == ToolBudget().per_agent
        while made.remaining(role):
            made.call(role, "get_risk_policy", {})


def test_numeric_limits_are_told_to_the_model() -> None:
    specs = {spec.name: spec for spec in gateway().specs("liquidity")}
    limit = specs["get_liquidity_events"].input_schema["properties"]["limit"]
    lookback = specs["get_market_snapshot"].input_schema["properties"]["lookback_bars"]
    assert limit["description"] == "minimum 1, maximum 20"
    assert "maximum" not in limit
    assert lookback["description"] == f"minimum 1, maximum {BARS_KEPT}"


def test_failed_result_has_no_id_the_model_could_cite() -> None:
    result = gateway().call("risk", "get_setups", {})
    assert json.loads(result.to_json())["result_id"] is None
    assert result.to_dict()["result_id"] == result.result_id


def test_economics_apply_each_fill_rate() -> None:
    """停損與停利的淨損益：進場、停損、停利各用自己的費率（數字取自真實試跑的 Setup）。"""
    rates = CostRates(entry_pct=0.02, stop_exit_pct=0.075, target_exit_pct=0.02)
    found = trade_economics(78026.0, 77961.0, 78156.3, rates)
    assert found.gross_reward_risk == pytest.approx(130.3 / 65.0)
    assert found.net_loss_per_unit == pytest.approx(65.0 + 15.6052 + 58.47075)
    assert found.net_profit_per_unit == pytest.approx(130.3 - 15.6052 - 15.63126)
    assert found.break_even_win_rate == pytest.approx(
        found.net_loss_per_unit / (found.net_loss_per_unit + found.net_profit_per_unit)
    )
    assert trade_economics(100.0, 99.9, 100.02, rates).break_even_win_rate is None


@pytest.mark.parametrize(
    ("order", "is_marketable", "entry"),
    [
        (EntryOrderType.LIMIT, False, 0.02),
        (EntryOrderType.LIMIT, True, 0.05),
        (EntryOrderType.MARKET, False, 0.075),
    ],
)
def test_cost_rates_follow_the_order_type(
    order: EntryOrderType, is_marketable: bool, entry: float
) -> None:
    rates = cost_rates(ExecutionConfig(entry_order=order), is_marketable=is_marketable)
    assert (rates.entry_pct, rates.stop_exit_pct, rates.target_exit_pct) == pytest.approx(
        (entry, 0.075, 0.02)
    )


def test_risk_preview_states_the_net_outcome_consistently() -> None:
    context = make_context()
    setup_id = context.signal.setup.setup_id
    arguments = {"setup_id": setup_id, "entry_plan_id": entry_plan_id(setup_id)}
    preview = ok(build_gateway(context, run_id=RUN_ID).call("risk", "risk_preview", arguments))
    assert preview["net_reward_risk"] < preview["gross_reward_risk"]
    # 與風險引擎估計的最大虧損使用同一組成本
    assert preview["estimated_net_profit_at_target"] / preview[
        "max_estimated_loss"
    ] == pytest.approx(preview["net_reward_risk"], rel=1e-6)
