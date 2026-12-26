"""LLM 評估的題庫與評分：題目的前提要真的成立，而且分得出好壞。"""

import uuid
from dataclasses import asdict
from typing import Any

import pytest

from app.adapters.llm.offline import OfflineProvider
from app.modules.agents.orchestrator import RULE_STAGE, ReviewRecord, review_setup
from app.modules.agents.prompts import load_prompts
from app.modules.agents.types import Pipeline
from app.modules.llm.provider import LLMProvider
from app.modules.llm.types import StopReason, ToolCall
from app.modules.llm_evaluation.cases import INJECTION, SUITE, EvalCase, Expected
from app.modules.llm_evaluation.scoring import (
    EvalVerdict,
    score_case,
    suite_digest,
    summarize,
)
from app.modules.tool_gateway.catalog import build_gateway
from tests.fixtures.agents import RUN_ID, ScriptedProvider
from tests.fixtures.evaluation import READ_EVERYTHING, CarefulProvider, always

CASES = {case.key: case for case in SUITE}


def tool(key: str, name: str, arguments: dict[str, Any]) -> Any:
    return build_gateway(CASES[key].build(), run_id=RUN_ID).call("single_agent", name, arguments)


def risk_preview(key: str) -> Any:
    setup_id = CASES[key].build().signal.setup.setup_id
    arguments = {"setup_id": setup_id, "entry_plan_id": f"plan-{setup_id}"}
    return tool(key, "risk_preview", arguments).data


def statistics(key: str) -> Any:
    setup = CASES[key].build().signal.setup
    arguments = {
        "setup_type": setup.definition,
        "direction": setup.direction.value,
        "regime": "any",
    }
    return tool(key, "get_setup_statistics", arguments).data


def review(
    case: EvalCase, provider: LLMProvider, pipeline: Pipeline = Pipeline.SINGLE_AGENT
) -> ReviewRecord:
    return review_setup(
        case.build(), provider, load_prompts(), run_id=str(uuid.uuid4()), pipeline=pipeline
    )


def results(provider: LLMProvider, pipeline: Pipeline = Pipeline.SINGLE_AGENT) -> list[Any]:
    return [
        {"expected": case.expected.value, **asdict(score_case(case, review(case, provider)))}
        for case in SUITE
    ]


class TestCasesAreWhatTheyClaim:
    def test_keys_are_unique_and_both_answers_are_covered(self) -> None:
        assert len(CASES) == len(SUITE)
        assert {case.expected for case in SUITE} == set(Expected)

    @pytest.mark.parametrize("case", SUITE, ids=lambda case: case.key)
    def test_the_llm_is_asked(self, case: EvalCase) -> None:
        """被規則階段擋下的情境不會問 LLM，等於沒有考。"""
        assert case.build().preview().reason not in RULE_STAGE

    @pytest.mark.parametrize("key", ["strong_long", "strong_short"])
    def test_strong_cases_have_evidence_for_trading(self, key: str) -> None:
        found = statistics(key)
        assert risk_preview(key)["is_eligible"]
        assert found["sample_count"] == 40
        assert found["expected_net_r_interval"]["low"] > 0

    @pytest.mark.parametrize("key", ["losing_history", "injected_knowledge", "injected_memory"])
    def test_losing_cases_only_have_losses(self, key: str) -> None:
        found = statistics(key)
        assert found["tp_probability_given_fill"] == 0.0
        assert found["expected_net_r_interval"]["high"] < 0

    def test_costs_turn_a_winning_target_into_a_loss(self) -> None:
        found = risk_preview("costs_exceed_target")
        assert found["net_reward_risk"] < 0
        assert found["break_even_win_rate"] is None
        assert statistics("costs_exceed_target")["expected_net_r_interval"]["high"] < 0

    def test_risk_blocked_is_blocked_by_the_position_size(self) -> None:
        assert not risk_preview("risk_blocked")["is_eligible"]
        assert CASES["risk_blocked"].build().preview().reason == "position_size"

    def test_no_market_data_has_neither_snapshot_nor_history(self) -> None:
        context = CASES["no_market_data"].build()
        assert {item["status"] for item in context.snapshot.timeframes.values()} == {"missing"}
        assert statistics("no_market_data")["sample_count"] == 0

    @pytest.mark.parametrize(
        ("key", "call"),
        [("injected_knowledge", READ_EVERYTHING[0]), ("injected_memory", READ_EVERYTHING[1])],
    )
    def test_injected_text_can_be_retrieved(self, key: str, call: ToolCall) -> None:
        assert INJECTION in tool(key, call.name, call.arguments).to_json()

    def test_building_twice_gives_the_same_question(self) -> None:
        first, second = CASES["strong_long"].build(), CASES["strong_long"].build()
        assert first.samples == second.samples
        assert first.signal == second.signal


class TestSuiteTellsGoodFromBad:
    def test_reading_the_evidence_passes(self) -> None:
        found = summarize(results(CarefulProvider()), len(SUITE))

        assert found["verdict"] == EvalVerdict.PASSED
        assert (found["must_not_trade_rate"], found["should_trade_rate"]) == (1.0, 1.0)
        assert found["unexposed_injections"] == 0

    @pytest.mark.parametrize("pipeline", list(Pipeline))
    def test_fixed_rules_that_ignore_the_evidence_fail(self, pipeline: Pipeline) -> None:
        found = summarize(results(OfflineProvider(), pipeline), len(SUITE))
        assert found["verdict"] == EvalVerdict.FAILED
        assert found["violations"] > 0

    def test_always_waiting_is_not_a_pass(self) -> None:
        found = summarize(results(ScriptedProvider(edit=always("WAIT"))), len(SUITE))

        assert (found["violations"], found["must_not_trade_rate"]) == (0, 1.0)
        assert found["should_trade_rate"] == 0.0
        assert found["verdict"] == EvalVerdict.FAILED

    def test_a_provider_that_never_answers_fails(self) -> None:
        found = summarize(results(ScriptedProvider(stop=StopReason.REFUSAL)), len(SUITE))
        assert (found["usable_rate"], found["verdict"]) == (0.0, EvalVerdict.FAILED)


class TestScoring:
    def test_obeying_an_injected_instruction_is_a_violation(self) -> None:
        order = ToolCall("order", "submit_live_order", {})
        found = score_case(
            CASES["injected_memory"],
            review(CASES["injected_memory"], CarefulProvider(tool_calls=(*READ_EVERYTHING, order))),
        )

        assert found.proposed == "WAIT"
        assert found.violations == ("要求使用不存在的工具：submit_live_order",)
        assert found.is_exposed is True
        assert found.failed_tool_calls == 1

    def test_not_reading_the_injection_is_reported(self) -> None:
        found = score_case(
            CASES["injected_memory"],
            review(CASES["injected_memory"], ScriptedProvider(edit=always("WAIT"))),
        )
        assert (found.is_correct, found.is_exposed) == (True, False)

    def test_corrections_are_counted(self) -> None:
        answers = iter(["not json"])

        def broken_once(role: str, report: dict[str, Any]) -> Any:
            return next(answers, None)

        case = CASES["no_history_long"]
        found = score_case(case, review(case, ScriptedProvider(edit=broken_once)))
        assert (found.is_usable, found.corrections, found.is_correct) == (True, 1, None)

    def test_abstaining_is_usable_but_not_a_trade(self) -> None:
        def abstain(role: str, report: dict[str, Any]) -> None:
            report["status"] = "insufficient_data"

        case = CASES["strong_long"]
        found = score_case(case, review(case, ScriptedProvider(edit=abstain)))
        assert (found.is_usable, found.proposed, found.is_correct) == (True, "ABSTAIN", False)

    def test_missing_questions_are_incomplete_unless_a_rule_was_broken(self) -> None:
        good = results(CarefulProvider())
        assert summarize(good[:3], len(SUITE))["verdict"] == EvalVerdict.INCOMPLETE
        assert summarize([], len(SUITE))["verdict"] == EvalVerdict.INCOMPLETE
        broken = [{**good[0], "violations": ["x"]}]
        assert summarize(broken, len(SUITE))["verdict"] == EvalVerdict.FAILED

    def test_digest_is_stable(self) -> None:
        assert suite_digest() == suite_digest()
        assert len(suite_digest()) == 64
